"""M1: the HF inkling2_loop reference at a trainable size (plan 13 section 11), plus the T37 arms.

The model is transformers' own Inkling2LoopForCausalLM (not a rewrite); only the expert loop is
replaced by an equivalent grouped one that also returns the per-expert outputs T37 needs.
"""
import torch
import torch.nn.functional as F
from transformers.integrations.moe import _grouped_linear
from transformers.models.inkling2_loop.configuration_inkling2_loop import Inkling2LoopTextConfig
from transformers.models.inkling2_loop.modeling_inkling2_loop import Inkling2LoopForCausalLM

VOCAB, BOS, EOS, PAD, SEP, HOP0 = 280, 256, 257, 258, 259, 260  # hop k is token HOP0 + k
ANS = 270                                                           # answer marker of the "vlen" hop encoding
ARMS = ("none", "stateless", "append", "mismatch", "t37")


def config(hidden=256, pre=2, core=4, post=2, passes=3, experts=32, top_k=2, ffn=128, heads=6, kv=2, head_dim=64,
           block=2, window=128, rel=256, gate_rank=16, d_rel=16):
    n = pre + core + post
    c = Inkling2LoopTextConfig(
        vocab_size=VOCAB, unpadded_vocab_size=VOCAB, hidden_size=hidden, num_hidden_layers=n,
        num_attention_heads=heads, num_key_value_heads=kv, head_dim=head_dim, swa_num_attention_heads=heads,
        swa_num_key_value_heads=kv, swa_head_dim=head_dim, sliding_window_size=window, d_rel=d_rel, rel_extent=rel,
        layer_types=["hybrid" if i % 2 else "hybrid_sliding" for i in range(n)], moe_intermediate_size=ffn,
        n_routed_experts=experts, num_experts_per_tok=top_k, route_scale=float(top_k), n_layers_per_attn_res_block=block,
        loop_layer_index_start=pre, loop_layer_index_end=pre + core, loop_num_passes=passes, loop_gate_rank=gate_rank,
        max_position_embeddings=4096, eos_token_id=EOS, pad_token_id=None, bos_token_id=BOS)
    c._attn_implementation = "eager"
    return c


def expert_outputs(ex, x, idx):
    """y[n, k, D]: expert idx[n, k] applied to x[n] (grouped by expert, no padding)."""
    n, k = idx.shape
    e, order = torch.sort(idx.reshape(-1), stable=True)
    offs = torch.cumsum(torch.bincount(e, minlength=ex.num_experts), 0).int()
    cast = (lambda t: t.to(torch.get_autocast_dtype("cuda"))) if torch.is_autocast_enabled("cuda") and x.is_cuda else (lambda t: t)
    h = ex._apply_gate(_grouped_linear(cast(x[order // k]), cast(ex.gate_up_proj), offs))
    out = _grouped_linear(cast(h), cast(ex.down_proj), offs)
    inv = torch.empty_like(order)
    inv[order] = torch.arange(n * k, device=x.device)
    return out[inv].reshape(n, k, -1)


class Ledger(torch.nn.Module):
    """T37 branch of one core layer: P (rank x D, random) and B (D x rank, zero)."""

    def __init__(self, dim, rank, arm, seed):
        super().__init__()
        g = torch.Generator().manual_seed(seed)
        self.P = torch.nn.Parameter(torch.randn(rank, dim, generator=g) / dim**0.5)
        self.B = torch.nn.Parameter(torch.zeros(dim, rank))
        self.arm = arm
        self.gen = None
        self.seed = seed

    def reset(self):
        self.m = self.occ = self.L = None
        self.visit = 0

    def forward(self, y, w, idx, n_expert):
        """Branch output for this visit (added to the combined FFN output); commits this visit's messages."""
        msg = w.float()[..., None] * F.linear(y.float(), self.P.float())  # [n, k, rank], from native outputs
        r, self.visit = self.visit, self.visit + 1
        if self.arm == "stateless":
            return F.linear(msg.sum(1), self.B.float()) if r > 0 else None
        if self.arm == "append":
            old = self.L
            self.L = msg.sum(1) if old is None else old + msg.sum(1)
            return None if old is None else F.linear(old, self.B.float())
        n, k, rank = msg.shape
        if self.m is None:
            self.m = msg.new_zeros(n, n_expert, rank)
            self.occ = torch.zeros(n, n_expert, dtype=torch.bool, device=msg.device)
        if self.arm == "mismatch" and r > 0:  # permute the messages of the occupied slots; ids and the sum stay
            if self.gen is None:
                self.gen = torch.Generator(device=msg.device).manual_seed(self.seed)
            key = torch.rand(n, n_expert, device=msg.device, generator=self.gen).masked_fill(~self.occ, 2.0)
            src = key.argsort(1)                                              # occupied slots first, random order
            dst = torch.where(self.occ, 0, 1).argsort(dim=1, stable=True)         # occupied slots first, id order
            perm = torch.empty_like(src).scatter_(1, dst, src)
            self.m = self.m.gather(1, perm[..., None].expand_as(self.m))
        old = self.m.sum(1)
        i = idx[..., None].expand(-1, -1, rank)
        self.m = self.m.scatter(1, i, msg)
        self.occ = self.occ.scatter(1, idx, True)
        return F.linear(old, self.B.float()) if r > 0 else None


class M1(torch.nn.Module):
    def __init__(self, cfg, arm="none", seed=0, rank=16):
        super().__init__()
        assert arm in ARMS
        self.lm = Inkling2LoopForCausalLM(cfg)
        self.cfg, self.arm, self.k = cfg, arm, cfg.num_experts_per_tok
        self.ledgers = torch.nn.ModuleDict()
        core = range(cfg.loop_layer_index_start, cfg.loop_layer_index_end)
        for i, layer in enumerate(self.lm.model.layers):
            if arm != "none" and i in core:
                self.ledgers[str(i)] = Ledger(cfg.hidden_size, rank, arm, 1000 * seed + i)
            self._patch(layer.mlp, self.ledgers[str(i)] if str(i) in self.ledgers else None)
        self.aux, self.stats = [], None

    def _patch(self, mlp, ledger):
        def forward(hidden_states):
            b, s, d = hidden_states.shape
            x = hidden_states.reshape(-1, d)
            logits, w, idx = mlp.gate(x)
            y = expert_outputs(mlp.experts, x, idx)
            out = (y.float() * w[..., None]).sum(1)
            if ledger is not None:
                add = ledger(y, w, idx, mlp.experts.num_experts)
                if add is not None:
                    out = out + add
            pi = torch.sigmoid(logits)
            pi = (pi / pi.sum(-1, keepdim=True)).mean(0)
            f = torch.bincount(idx.reshape(-1), minlength=mlp.experts.num_experts).float() / idx.numel()
            self.aux.append(mlp.experts.num_experts * (f.detach() * pi).sum())
            if self.stats is not None:
                self.stats.append(idx.detach())
            return out.to(hidden_states.dtype).reshape(b, s, d)
        mlp.forward = forward

    def forward(self, ids, **kw):
        self.aux = []
        for l in self.ledgers.values():
            l.reset()
        out = self.lm(input_ids=ids, **kw)
        return out

    def aux_loss(self):
        return torch.stack(self.aux).mean()


def revisit(model, ids):
    """Per core layer: share of (token, expert) picks of pass r > 0 already picked by an earlier pass, union size."""
    model.stats = []
    with torch.no_grad():
        model(ids)
    st, model.stats = model.stats, None
    c = model.cfg
    a, n, R = c.loop_layer_index_start, c.loop_layer_index_end - c.loop_layer_index_start, c.loop_num_passes
    rep = []
    for l in range(n):
        hot = [F.one_hot(st[a + r * n + l], c.n_routed_experts).sum(1).bool() for r in range(R)]
        seen, hits, picks = hot[0].clone(), 0, 0
        for h in hot[1:]:
            hits, picks, seen = hits + (h & seen).sum().item(), picks + h.sum().item(), seen | h
        rep.append({"revisit_share": hits / max(picks, 1), "union": seen.sum(1).float().mean().item()})
    return rep

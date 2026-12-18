"""T52 LPW02: differentiable text-only A4 (inkling2_loop) with frozen packed experts (NVFP4 / MXFP8 bytes).

Own implementation on top of the transformers modeling code: the released expert bytes stay on the GPU and
are dequantized per expert inside the forward / backward (same formulas as transformers'
Inkling2LoopDequantizeExperts), so a 24 GB card can hold the text model and LoRA gradients flow to the
attention Q / O projections. Nothing here trains the experts or the router.
"""
import math
import os
import re

import torch
import torch.nn as nn
import torch.nn.functional as F
import numpy as np
from safetensors import safe_open
from torch.utils.checkpoint import checkpoint
from transformers import AutoConfig
import transformers.conversion_mapping as conversion_mapping
from transformers.models.inkling2_loop import modeling_inkling2_loop as M

E2M1 = (0.0, 0.5, 1.0, 1.5, 2.0, 3.0, 4.0, 6.0, -0.0, -0.5, -1.0, -1.5, -2.0, -3.0, -4.0, -6.0)
FP32_PARTS = ("e_score_correction_bias", "mlp.gate.weight", "post_attention_convolution", "post_mlp_convolution",
              "sconv.conv1d", "attention_input", "mlp_input", "final_input", "message_input", "message_gate_proj",
              "forget_gate_proj")  # transformers' _keep_in_fp32_modules_strict


CHUNK = int(os.environ.get("LPW_CHUNK", "8"))  # experts decoded and multiplied together


class Tables:
    """Byte -> value tables, built once per device."""

    def __init__(self, device):
        byte = torch.arange(256)
        vals = torch.tensor(E2M1, dtype=torch.float32)
        self.e2m1_pair = torch.stack((vals[byte & 15], vals[byte >> 4]), -1).to(device)  # low nibble first
        self.e4m3 = torch.arange(256, dtype=torch.uint8).view(torch.float8_e4m3fn).float().to(device)
        self.e8m0 = torch.exp2(torch.arange(256, dtype=torch.float32) - 127).to(device)


class ExpertWeights:
    """One stack (w13 or w2) of a layer, as released."""

    def __init__(self, parts, device, tables):
        self.t = tables
        self.codes = parts["weight"].view(torch.uint8).to(device)
        self.scales = parts["weight_scale"].view(torch.uint8).to(device)
        self.nvfp4 = "weight_amax" in parts
        if self.nvfp4:
            amax = parts["weight_amax"].float().reshape(-1)
            denom = parts["weight_outer_scale_denominator"].float().reshape(-1)
            self.factor = (amax / denom).to(device)  # one denominator per stack
        else:
            self.factor = None

    @property
    def shape(self):
        E, N = self.codes.shape[:2]
        return E, N, self.codes.shape[2] * (2 if self.nvfp4 else 1)

    def dense_many(self, es, dtype):
        """(len(es), N, K) weights of several experts, decoded together."""
        i = torch.as_tensor(es, device=self.codes.device)
        c, s = self.codes[i].int(), self.scales[i].int()
        if self.nvfp4:
            block = self.t.e4m3.index_select(0, s.reshape(-1)).view(*s.shape)
            v = self.t.e2m1_pair.index_select(0, c.reshape(-1)).view(*block.shape, 16)
            v = v * block[..., None] * self.factor[i].view(-1, *([1] * (block.dim())))
        else:
            block = self.t.e8m0.index_select(0, s.reshape(-1)).view(*s.shape)
            v = self.t.e4m3.index_select(0, c.reshape(-1)).view(*block.shape, 32) * block[..., None]
        return v.reshape(len(es), c.shape[1], -1).to(dtype)

    def dense(self, e, dtype):
        c, s = self.codes[e].long(), self.scales[e].long()
        if self.nvfp4:
            block = self.t.e4m3[s]  # (N, K / 16)
            v = self.t.e2m1_pair[c].reshape(*block.shape, 16) * block[..., None] * self.factor[e]
        else:
            block = self.t.e8m0[s]  # (N, K / 32)
            v = self.t.e4m3[c].reshape(*block.shape, 32) * block[..., None]
        return v.reshape(c.shape[0], -1).to(dtype)


class PackedExpertsFn(torch.autograd.Function):
    @staticmethod
    def forward(ctx, x, idx, w, mod):
        ctx.mod, ctx.idx = mod, idx
        ctx.save_for_backward(x, w)
        with torch.no_grad():
            return mod.run(x, idx, w)

    @staticmethod
    def backward(ctx, dy):
        x, w = ctx.saved_tensors
        dx, dw = ctx.mod.vjp(x, ctx.idx, w, dy)
        return dx, None, dw, None


class PackedExperts(nn.Module):
    """Drop-in for Inkling2LoopExperts with frozen released bytes (weights are not parameters)."""

    def __init__(self, config):
        super().__init__()
        self.num_experts = config.n_routed_experts
        self.act_fn = M.Inkling2LoopSoftcappedSwiGLU(config)
        self.w13 = self.w2 = None

    # shadows the parameters of the original class (transformers' _init_weights writes them)
    gate_up_proj = property(lambda self: nn.Parameter(torch.empty(0), requires_grad=False))
    down_proj = property(lambda self: nn.Parameter(torch.empty(0), requires_grad=False))

    def expert(self, e, x):
        y = F.linear(x, self.w13.dense(e, x.dtype))
        h = self.act_fn(y[..., 0::2], y[..., 1::2])  # released row order: g0, u0, g1, u1, ...
        return F.linear(h, self.w2.dense(e, x.dtype))

    def segments(self, idx):
        flat = idx.reshape(-1)
        order = torch.argsort(flat, stable=True)
        counts = torch.bincount(flat, minlength=self.num_experts + 1).tolist()
        pos, k = 0, idx.shape[1]
        for e, n in enumerate(counts):
            if n and e < self.num_experts:
                rows = order[pos:pos + n]
                yield e, rows // k, rows % k
            pos += n

    def run_loop(self, x, idx, w):  # reference path, one expert at a time
        out = torch.zeros_like(x, dtype=torch.float32)
        for e, t, s in self.segments(idx):
            o = self.expert(e, x[t])
            out.index_add_(0, t, o.float() * w[t, s, None].float())
        return out.to(x.dtype)

    def groups(self, idx):
        """Experts with at least one token, by falling token count, in chunks of CHUNK: padded pair indices."""
        k, flat = idx.shape[1], idx.reshape(-1)
        order = torch.argsort(flat, stable=True).cpu().numpy()
        counts = torch.bincount(flat, minlength=self.num_experts + 1).cpu().numpy()
        start = counts.cumsum() - counts
        used = [e for e in range(self.num_experts) if counts[e]]
        used.sort(key=lambda e: -counts[e])
        for a in range(0, len(used), CHUNK):
            es = used[a:a + CHUNK]
            width = int(counts[es[0]])
            pos = np.full((len(es), width), -1, dtype=np.int64)
            for r, e in enumerate(es):
                pos[r, :counts[e]] = order[start[e]:start[e] + counts[e]]
            pos = torch.from_numpy(pos).to(idx.device)
            mask = pos >= 0
            pair = pos.clamp_min(0)
            yield es, pair, mask

    def chunk_weights(self, es, dtype):
        first = self.w13.dense_many(es, dtype)
        return first, self.w2.dense_many(es, dtype)

    def chunk_forward(self, x, W1, W2, t, mask):
        y = torch.bmm(x * mask[..., None], W1.transpose(1, 2))
        h = self.act_fn(y[..., 0::2], y[..., 1::2])
        return torch.bmm(h, W2.transpose(1, 2))

    def run(self, x, idx, w):
        # each (token, slot) pair writes its own row and the slots are summed at the end: index_add_ with
        # repeated tokens is order-dependent on CUDA, this is not
        N, k = idx.shape
        flat_w = w.reshape(-1, 1).float()
        out = torch.zeros(N * k, x.shape[1], device=x.device, dtype=torch.float32)
        for es, pair, mask in self.groups(idx):
            W1, W2 = self.chunk_weights(es, x.dtype)
            o = self.chunk_forward(x[pair // k], W1, W2, pair, mask)
            rows = mask.reshape(-1).nonzero().squeeze(-1)
            p = pair.reshape(-1)[rows]
            out.index_copy_(0, p, o.reshape(-1, o.shape[-1])[rows].float() * flat_w[p])
        return out.view(N, k, -1).sum(1).to(x.dtype)

    def vjp(self, x, idx, w, dy):
        N, k = idx.shape
        flat_w = w.reshape(-1, 1).float()
        gx = torch.zeros(N * k, x.shape[1], device=x.device, dtype=torch.float32)
        dw = torch.zeros(N * k, device=x.device, dtype=w.dtype)
        dy = dy.float()
        for es, pair, mask in self.groups(idx):
            W1, W2 = self.chunk_weights(es, x.dtype)
            rows = mask.reshape(-1).nonzero().squeeze(-1)
            p = pair.reshape(-1)[rows]
            t = p // k
            xe = x[pair // k].detach().requires_grad_(True)
            with torch.enable_grad():
                o = self.chunk_forward(xe, W1, W2, pair, mask)
            cot = torch.zeros_like(o)
            flat_o = o.detach().reshape(-1, o.shape[-1])[rows].float()
            cot.reshape(-1, cot.shape[-1])[rows] = (dy[t] * flat_w[p]).to(cot.dtype)
            (g,) = torch.autograd.grad(o, xe, cot)
            gx.index_copy_(0, p, g.reshape(-1, g.shape[-1])[rows].float())
            dw.index_copy_(0, p, (dy[t] * flat_o).sum(-1).to(dw.dtype))
        return gx.view(N, k, -1).sum(1).to(x.dtype), dw.view(N, k)

    def vjp_loop(self, x, idx, w, dy):
        dx = torch.zeros_like(x, dtype=torch.float32)
        dw = torch.zeros_like(w)
        dy = dy.float()
        for e, t, s in self.segments(idx):
            xe = x[t].detach().requires_grad_(True)
            with torch.enable_grad():
                o = self.expert(e, xe)
                (g,) = torch.autograd.grad(o, xe, (dy[t] * w[t, s, None].float()).to(o.dtype))
            dx.index_add_(0, t, g.float())
            dw[t, s] = (dy[t] * o.detach().float()).sum(-1).to(dw.dtype)
        return dx.to(x.dtype), dw

    def forward(self, hidden_states, top_k_index, top_k_weights):
        return PackedExpertsFn.apply(hidden_states, top_k_index, top_k_weights, self)


class LoRA(nn.Module):
    """Frozen linear + FP32 low-rank update, y = base(x) + alpha / r * B(A x), B = 0 at start."""

    def __init__(self, base, r, alpha):
        super().__init__()
        self.base, self.scale = base, alpha / r
        w = base.weight
        self.A = nn.Parameter(torch.empty(r, w.shape[1], device=w.device, dtype=torch.float32))
        self.B = nn.Parameter(torch.zeros(w.shape[0], r, device=w.device, dtype=torch.float32))
        nn.init.kaiming_uniform_(self.A, a=math.sqrt(5))

    def forward(self, x):
        y = self.base(x)
        return y + (F.linear(F.linear(x.float(), self.A), self.B) * self.scale).to(y.dtype)


def renames(text_only=True):
    return conversion_mapping.get_checkpoint_conversion_mapping("inkling2_loop_text")


def hf_name(key, rules):
    for rule in rules:
        if type(rule).__name__.endswith("Rename") or type(rule).__name__ == "WeightRenaming":
            key = rule.rename_source_key(key)[0]
    return key


def cast_dtype(name):
    return torch.float32 if any(p in name for p in FP32_PARTS) else torch.bfloat16


def load_text_model(path, passes=None, device="cuda", log=print):
    cfg = AutoConfig.from_pretrained(path)
    tcfg = cfg.get_text_config()
    tcfg._attn_implementation = "eager"
    if passes:
        tcfg.loop_num_passes = passes
    M.Inkling2LoopExperts = PackedExperts
    original_init = M.Inkling2LoopPreTrainedModel._init_weights
    M.Inkling2LoopPreTrainedModel._init_weights = lambda self, m: None
    prev = torch.get_default_dtype()
    torch.set_default_dtype(torch.bfloat16)
    try:
        with torch.device(device):
            model = M.Inkling2LoopForCausalLM(tcfg)
    finally:
        torch.set_default_dtype(prev)
        M.Inkling2LoopPreTrainedModel._init_weights = original_init
    rules = renames()
    tables = Tables(device)
    unpadded = tcfg.unpadded_vocab_size
    wanted = {k for k in model.state_dict() if ".mlp.experts." not in k}
    loaded, experts, queries = set(), {}, {}
    files = sorted(__import__("pathlib").Path(path).glob("model-*.safetensors"))
    for f in files:
        with safe_open(f, framework="pt", device="cpu") as st:
            for key in st.keys():
                if ".visual." in key:
                    continue
                m = re.match(r"model\.llm\.layers\.(\d+)\.mlp\.experts\.(w13|w2)_(.+)$", key)
                if m:
                    experts.setdefault((int(m[1]), m[2]), {})[m[3]] = st.get_tensor(key)
                    continue
                t = st.get_tensor(key)
                if "middle_cycle_cross_pass" in key:
                    queries["kv" if "kv" in key else "main"] = t
                    continue
                name = hf_name(key, rules)
                if name == "lm_head.weight":
                    t = t[:unpadded]
                set_param(model, name, t.to(device=device, dtype=cast_dtype(name)))
                loaded.add(name)
    if queries:  # (2 * layers, H) pairs -> (layers, 4, H): query, key, value, mlp
        q = queries["main"].unflatten(0, (-1, 2))
        kv = queries["kv"].unflatten(0, (-1, 2))
        t = torch.cat([q[:, :1], kv, q[:, 1:]], dim=1)
        name = "model.message_input.query"
        set_param(model, name, t.to(device=device, dtype=cast_dtype(name)))
        loaded.add(name)
    missing, extra = wanted - loaded, loaded - wanted
    if missing or extra:
        raise RuntimeError("missing %s unexpected %s" % (sorted(missing)[:8], sorted(extra)[:8]))
    n_layers = len(model.model.layers)
    for (i, proj), parts in sorted(experts.items()):
        setattr(model.model.layers[i].mlp.experts, proj, ExpertWeights(parts, device, tables))
        experts[(i, proj)] = None
    if {(i, p) for i in range(n_layers) for p in ("w13", "w2")} != set(experts):
        raise RuntimeError("expert stacks incomplete")
    if device == "cuda":
        torch.cuda.empty_cache()
    for p in model.parameters():
        p.requires_grad_(False)
    model.eval()
    return model


def set_param(model, name, tensor):
    parent, leaf = name.rsplit(".", 1) if "." in name else ("", name)
    module = model.get_submodule(parent)
    store = "_parameters" if leaf in module._parameters else "_buffers" if leaf in module._buffers else None
    old = getattr(module, store)[leaf] if store else None
    if old is None:
        raise RuntimeError("not a parameter or buffer: " + name)
    if tuple(old.shape) != tuple(tensor.shape):
        raise RuntimeError("shape mismatch %s %s %s" % (name, tuple(old.shape), tuple(tensor.shape)))
    getattr(module, store)[leaf] = nn.Parameter(tensor, requires_grad=False) if store == "_parameters" else tensor


def attach_lora(model, r=8, alpha=16):
    """LoRA on q_proj.linear and o_proj.linear of the loop core layers only (o_proj.gate_proj is not touched)."""
    cfg = model.config
    params = []
    for i in range(cfg.loop_layer_index_start, cfg.loop_layer_index_end):
        attn = model.model.layers[i].self_attn
        for holder in (attn.q_proj, attn.o_proj):
            holder.linear = LoRA(holder.linear, r, alpha)
            params += [holder.linear.A, holder.linear.B]
    return params


def chunked_loss(model, hidden, labels, chunk=256):
    """Mean next-token CE, the head evaluated in recomputed chunks so that no full-logits tensor is kept."""
    def piece(h, y):
        return F.cross_entropy(model.logit_softcap(model.lm_head(h).float()), y, reduction="sum")
    total = hidden.new_zeros((), dtype=torch.float32)
    h, y = hidden[0, :-1], labels[0, 1:]
    for a in range(0, h.shape[0], chunk):
        total = total + checkpoint(piece, h[a:a + chunk], y[a:a + chunk], use_reentrant=False)
    return total / h.shape[0]


def forward_hidden(model, ids):
    return model.model(input_ids=ids, use_cache=False).last_hidden_state

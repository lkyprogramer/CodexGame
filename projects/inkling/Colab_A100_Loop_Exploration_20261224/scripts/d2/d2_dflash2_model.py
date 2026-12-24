#!/usr/bin/env python3
"""Faithful PyTorch port of incoai/Inkling-2-Mini-DFlash2 matching dflash2.rs + dspark.cu.

Supports:
  - Exact inference & greedy candidate selector walk (`draft_step`)
  - Fast batched training forward over arbitrary (context, block_start) windows (`forward_blocks`)
  - Target tap capture helper (`forward_target_with_taps`) for 48-visit (R3) or 36-visit (R2) Inkling2
"""
import json
import math
import pathlib

import torch
import torch.nn as nn
import torch.nn.functional as F
from safetensors.torch import load_file


class RMSNorm(nn.Module):
    def __init__(self, dim: int, eps: float = 1e-6):
        super().__init__()
        self.eps = eps
        self.weight = nn.Parameter(torch.ones(dim, dtype=torch.bfloat16))

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        xf = x.float()
        y = xf * torch.rsqrt(xf.pow(2).mean(-1, keepdim=True) + self.eps)
        return (y * self.weight.float()).to(x.dtype)


def neox_rope(x: torch.Tensor, positions: torch.Tensor, theta: float = 10000.0) -> torch.Tensor:
    """Apply NeoX rotate-half RoPE.
    x: (B, L, H, D), positions: (B, L) or (L,)
    """
    if positions.dim() == 1:
        positions = positions.unsqueeze(0)
    hd = x.shape[-1]
    half = hd // 2
    inv_freq = 1.0 / (theta ** (torch.arange(0, hd, 2, device=x.device, dtype=torch.float32) / hd))
    freqs = positions.float().unsqueeze(-1) * inv_freq  # (B, L, half)
    cos = freqs.cos().unsqueeze(-2)  # (B, L, 1, half)
    sin = freqs.sin().unsqueeze(-2)
    xf = x.float()
    x1, x2 = xf[..., :half], xf[..., half:]
    out = torch.cat([x1 * cos - x2 * sin, x2 * cos + x1 * sin], dim=-1)
    return out.to(x.dtype)


class DynamicConv2Tap(nn.Module):
    """Matches astral_df2_conv in dspark.cu (conv_kernel_size=2, conv_group_size=16)."""

    def __init__(self, dim: int = 2304, group_size: int = 16):
        super().__init__()
        self.dim = dim
        self.group_size = group_size
        self.groups = dim // group_size
        self.base_kernel = nn.Parameter(torch.zeros(2, 2, dim, dtype=torch.bfloat16))
        self.kernel_projection = nn.Linear(dim, 4 * self.groups, bias=False, dtype=torch.bfloat16)

    def proj(self, hn: torch.Tensor) -> torch.Tensor:
        # (B, nb, 4 * groups) -> (B, nb, 2, 2, groups)
        return self.kernel_projection(hn).view(*hn.shape[:-1], 2, 2, self.groups)

    def apply(self, x: torch.Tensor, dyn: torch.Tensor, side: int) -> torch.Tensor:
        # dyn: (B, nb, 2, 2, groups)
        xf = x.float()
        df = dyn[..., side, :, :].float().repeat_interleave(self.group_size, dim=-1)  # (B, nb, 2, dim)
        b0 = self.base_kernel[side, 0].float()
        b1 = self.base_kernel[side, 1].float()
        w0 = b0 + df[:, :, 0, :]
        w1 = b1 + df[:, :, 1, :]
        y = w0 * xf
        if xf.shape[1] > 1:
            prev = torch.zeros_like(xf)
            prev[:, 1:, :] = xf[:, :-1, :]
            y = y + w1 * prev
        return y.to(x.dtype)


class DFlash2MLP(nn.Module):
    def __init__(self, hidden_size: int, intermediate_size: int):
        super().__init__()
        self.gate_proj = nn.Linear(hidden_size, intermediate_size, bias=False, dtype=torch.bfloat16)
        self.up_proj = nn.Linear(hidden_size, intermediate_size, bias=False, dtype=torch.bfloat16)
        self.down_proj = nn.Linear(intermediate_size, hidden_size, bias=False, dtype=torch.bfloat16)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.down_proj(F.silu(self.gate_proj(x)) * self.up_proj(x))


class DFlash2Attention(nn.Module):
    def __init__(self, hidden_size: int, num_heads: int, num_kv_heads: int, head_dim: int, eps: float):
        super().__init__()
        self.num_heads = num_heads
        self.num_kv_heads = num_kv_heads
        self.head_dim = head_dim
        self.num_kv_groups = num_heads // num_kv_heads
        self.scale = head_dim ** -0.5
        self.q_proj = nn.Linear(hidden_size, num_heads * head_dim, bias=False, dtype=torch.bfloat16)
        self.k_proj = nn.Linear(hidden_size, num_kv_heads * head_dim, bias=False, dtype=torch.bfloat16)
        self.v_proj = nn.Linear(hidden_size, num_kv_heads * head_dim, bias=False, dtype=torch.bfloat16)
        self.o_proj = nn.Linear(num_heads * head_dim, hidden_size, bias=False, dtype=torch.bfloat16)
        self.q_norm = RMSNorm(head_dim, eps=eps)
        self.k_norm = RMSNorm(head_dim, eps=eps)

    def project_kv(self, x: torch.Tensor, pos: torch.Tensor, theta: float):
        B, L, _ = x.shape
        k = self.k_proj(x).view(B, L, self.num_kv_heads, self.head_dim)
        k = neox_rope(self.k_norm(k), pos, theta=theta)
        v = self.v_proj(x).view(B, L, self.num_kv_heads, self.head_dim)
        return k, v

    def forward_block(self, x_in: torch.Tensor, k_ctx: torch.Tensor, v_ctx: torch.Tensor, pos_blk: torch.Tensor, theta: float, attn_mask=None):
        """x_in: (B, nb, H); k_ctx, v_ctx: (B, L_ctx, KVH, D); pos_blk: (B, nb)."""
        B, nb, _ = x_in.shape
        q = self.q_proj(x_in).view(B, nb, self.num_heads, self.head_dim)
        q = neox_rope(self.q_norm(q), pos_blk, theta=theta)
        k_b, v_b = self.project_kv(x_in, pos_blk, theta=theta)
        k = torch.cat([k_ctx, k_b], dim=1)  # (B, L_ctx + nb, KVH, D)
        v = torch.cat([v_ctx, v_b], dim=1)
        # Expand KV for GQA
        k = k.transpose(1, 2).repeat_interleave(self.num_kv_groups, dim=1)  # (B, H, Lk, D)
        v = v.transpose(1, 2).repeat_interleave(self.num_kv_groups, dim=1)
        q = q.transpose(1, 2)  # (B, H, nb, D)
        # Explicit attention (non-causal inside block; attn_mask masks invalid ctx keys if padded)
        scores = torch.matmul(q.float(), k.float().transpose(-2, -1)) * self.scale
        if attn_mask is not None:
            scores = scores.masked_fill(~attn_mask, float("-inf"))
        probs = F.softmax(scores, dim=-1).to(v.dtype)
        out = torch.matmul(probs, v).transpose(1, 2).contiguous().view(B, nb, self.num_heads * self.head_dim)
        return self.o_proj(out)


class DFlash2Layer(nn.Module):
    def __init__(self, hidden_size: int, intermediate_size: int, num_heads: int, num_kv_heads: int, head_dim: int, eps: float, conv_group: int):
        super().__init__()
        self.input_layernorm = RMSNorm(hidden_size, eps=eps)
        self.attention_conv = DynamicConv2Tap(hidden_size, conv_group)
        self.self_attn = DFlash2Attention(hidden_size, num_heads, num_kv_heads, head_dim, eps)
        self.post_attention_layernorm = RMSNorm(hidden_size, eps=eps)
        self.mlp_conv = DynamicConv2Tap(hidden_size, conv_group)
        self.mlp = DFlash2MLP(hidden_size, intermediate_size)

    def forward(self, x: torch.Tensor, k_ctx: torch.Tensor, v_ctx: torch.Tensor, pos_blk: torch.Tensor, theta: float, attn_mask=None):
        hn = self.input_layernorm(x)
        dyn_a = self.attention_conv.proj(hn)
        x_in = self.attention_conv.apply(hn, dyn_a, 0)
        ao = self.self_attn.forward_block(x_in, k_ctx, v_ctx, pos_blk, theta, attn_mask=attn_mask)
        x = x + self.attention_conv.apply(ao, dyn_a, 1)

        hn = self.post_attention_layernorm(x)
        dyn_m = self.mlp_conv.proj(hn)
        m_in = self.mlp_conv.apply(hn, dyn_m, 0)
        mo = self.mlp(m_in)
        x = x + self.mlp_conv.apply(mo, dyn_m, 1)
        return x


class CandidateSelector(nn.Module):
    def __init__(self, hidden_size: int, rank: int, vocab_size: int):
        super().__init__()
        self.hidden_projection = nn.Linear(hidden_size, rank, bias=False, dtype=torch.bfloat16)
        self.predecessor_codebook = nn.Parameter(torch.zeros(vocab_size, rank, dtype=torch.bfloat16))
        self.successor_codebook = nn.Parameter(torch.zeros(vocab_size, rank, dtype=torch.bfloat16))

    def select_greedy(self, hid_draft: torch.Tensor, logits_draft: torch.Tensor, anchor_ids: torch.Tensor, top_k: int = 16, cap: float = 30.0):
        """hid_draft: (B, nd, H), logits_draft: (B, nd, V_valid), anchor_ids: (B,)."""
        B, nd, _ = hid_draft.shape
        gates = self.hidden_projection(hid_draft).float()  # (B, nd, R)
        top_v, top_i = torch.topk(logits_draft.float(), k=top_k, dim=-1)  # (B, nd, K)
        prev = anchor_ids.long()
        drafts = []
        for i in range(nd):
            pv = self.predecessor_codebook[prev].float()  # (B, R)
            q_vec = pv * gates[:, i, :]  # (B, R)
            c_idx = top_i[:, i, :]  # (B, K)
            sv = self.successor_codebook[c_idx].float()  # (B, K, R)
            corr = torch.einsum("br,bkr->bk", q_vec, sv)
            score = top_v[:, i, :] + corr
            if cap > 0:
                score = cap * torch.tanh(score / cap)
            pick = score.argmax(dim=-1)  # (B,)
            tok = c_idx.gather(1, pick.unsqueeze(-1)).squeeze(-1)
            drafts.append(tok)
            prev = tok
        return torch.stack(drafts, dim=1)  # (B, nd)

    def score_candidates(self, hid_draft: torch.Tensor, cand_ids: torch.Tensor, cand_logits: torch.Tensor, prev_ids: torch.Tensor, cap: float = 30.0):
        """Differentiable selector scoring for teacher-forced path training.
        hid_draft: (B, nd, H), cand_ids: (B, nd, K), cand_logits: (B, nd, K), prev_ids: (B, nd).
        Returns scores: (B, nd, K).
        """
        gates = self.hidden_projection(hid_draft).float()  # (B, nd, R)
        pv = self.predecessor_codebook[prev_ids.long()].float()  # (B, nd, R)
        q_vec = pv * gates
        sv = self.successor_codebook[cand_ids.long()].float()  # (B, nd, K, R)
        corr = torch.einsum("bnr,bnkr->bnk", q_vec, sv)
        score = cand_logits.float() + corr
        if cap > 0:
            score = cap * torch.tanh(score / cap)
        return score


class DFlash2DraftModel(nn.Module):
    def __init__(self, cfg: dict):
        super().__init__()
        self.cfg = cfg
        dc = cfg["dflash_config"]
        self.hidden_size = cfg["hidden_size"]
        self.num_layers = cfg["num_hidden_layers"]
        self.num_heads = cfg["num_attention_heads"]
        self.num_kv_heads = cfg["num_key_value_heads"]
        self.head_dim = cfg["head_dim"]
        self.inter = cfg["intermediate_size"]
        self.eps = cfg["rms_norm_eps"]
        self.theta = float(cfg.get("rope_parameters", {}).get("rope_theta", 10000.0))
        self.window = int(cfg["sliding_window"])
        self.block_size = int(dc["block_size"])
        self.mask_token_id = int(dc["mask_token_id"])
        self.rank = int(dc["selector_rank"])
        self.top_k = int(dc["selector_top_k"])
        self.cap = float(dc.get("final_logit_softcapping", 30.0))
        self.n_taps = len(dc["target_layer_ids"])
        self.vocab_size = int(cfg["vocab_size"])

        self.fc = nn.Linear(self.n_taps * self.hidden_size, self.hidden_size, bias=False, dtype=torch.bfloat16)
        self.hidden_norm = RMSNorm(self.hidden_size, eps=self.eps)
        self.layers = nn.ModuleList([
            DFlash2Layer(self.hidden_size, self.inter, self.num_heads, self.num_kv_heads, self.head_dim, self.eps, int(dc["conv_group_size"]))
            for _ in range(self.num_layers)
        ])
        self.norm = RMSNorm(self.hidden_size, eps=self.eps)
        self.candidate_selector = CandidateSelector(self.hidden_size, self.rank, self.vocab_size)

    @classmethod
    def from_pretrained_dir(cls, path: str, device="cuda"):
        p = pathlib.Path(path)
        cfg = json.loads((p / "config.json").read_text())
        with torch.device("cpu"):
            model = cls(cfg)
        sd = load_file(str(p / "model.safetensors"), device="cpu")
        missing, unexpected = model.load_state_dict(sd, strict=True)
        assert not missing and not unexpected, f"missing={missing} unexpected={unexpected}"
        return model.to(device)

    def encode_context(self, ctx_feats: torch.Tensor, pos_ctx: torch.Tensor):
        """ctx_feats: (B, L_ctx, 4 * H); pos_ctx: (B, L_ctx)."""
        c = self.hidden_norm(self.fc(ctx_feats))
        kv_list = [lyr.self_attn.project_kv(c, pos_ctx, self.theta) for lyr in self.layers]
        return kv_list

    def forward_blocks(
        self,
        ctx_feats: torch.Tensor,
        ctx_lens: torch.Tensor,
        block_starts: torch.Tensor,
        anchor_embs: torch.Tensor,
        mask_emb: torch.Tensor,
    ) -> torch.Tensor:
        """Forward a batch of (ctx, block) pairs.
        ctx_feats: (B, L_max, 4 * H) bf16
        ctx_lens: (B,) long — number of valid context tokens (0..ctx_len-1, strictly < block_start)
        block_starts: (B,) long — position of anchor token (usually == ctx_lens)
        anchor_embs: (B, H) bf16 — normalized target embedding of anchor token
        mask_emb: (H,) bf16 — normalized target embedding of mask_token_id
        Returns hid_draft: (B, block_size - 1, H) (positions 1..block_size-1).
        """
        B, L_max, _ = ctx_feats.shape
        nb = self.block_size
        pos_ctx = torch.arange(L_max, device=ctx_feats.device).unsqueeze(0).expand(B, L_max)
        kv_list = self.encode_context(ctx_feats, pos_ctx)

        # Build block input: [anchor_emb, mask_emb * (nb - 1)]
        x = mask_emb.view(1, 1, -1).expand(B, nb, -1).clone()
        x[:, 0, :] = anchor_embs
        pos_blk = block_starts.unsqueeze(1) + torch.arange(nb, device=ctx_feats.device).unsqueeze(0)  # (B, nb)

        # Mask: valid ctx positions satisfy j < ctx_lens[b] and j >= (block_start + nb - window); all block keys valid
        ctx_valid = pos_ctx < ctx_lens.unsqueeze(1)  # (B, L_max)
        lo = (block_starts + nb - self.window).clamp_min(0).unsqueeze(1)
        ctx_win = pos_ctx >= lo
        ctx_keep = ctx_valid & ctx_win  # (B, L_max)
        blk_keep = torch.ones((B, nb), device=ctx_feats.device, dtype=torch.bool)
        key_mask = torch.cat([ctx_keep, blk_keep], dim=1)  # (B, L_max + nb)
        attn_mask = key_mask[:, None, None, :]  # broadcast over heads & queries

        for lyr, (k_ctx, v_ctx) in zip(self.layers, kv_list):
            x = lyr(x, k_ctx, v_ctx, pos_blk, self.theta, attn_mask=attn_mask)
        hid = self.norm(x)
        return hid[:, 1:, :]


def forward_target_with_taps(model, input_ids: torch.Tensor, attention_mask: torch.Tensor | None, tap_visits: list[int], mode: str = "pre"):
    """Run target Inkling2 model and capture hidden states at specified visit indices.
    tap_visits must be sorted unique with tap_visits[-1] == total_visits (36 for R2, 48 for R3).
    mode='pre': capture residual entering layer visit v (matches dflash2.rs doc!).
    mode='post': capture residual exiting layer visit v-1 (for ablation sanity check).
    Returns dict(final_hidden=..., taps=tensor (B, L, len(tap_visits) * H)).
    """
    n_passes = model.config.loop_num_passes
    total_visits = 6 + 12 * n_passes + 6
    assert tap_visits[-1] == total_visits, f"Expected last tap {total_visits}, got {tap_visits[-1]}"
    wanted = set(tap_visits[:-1])
    captured = {}
    visit_ctr = {"i": 0}
    handles = []

    if mode == "pre":
        def mk_pre():
            def fn(mod, args):
                v = visit_ctr["i"]
                if v in wanted:
                    captured[v] = args[0].detach()
                visit_ctr["i"] += 1
            return fn
        for lyr in model.model.layers:
            handles.append(lyr.register_forward_pre_hook(mk_pre()))
    else:
        def mk_post():
            def fn(mod, args, out):
                visit_ctr["i"] += 1
                v = visit_ctr["i"]
                if v in wanted:
                    captured[v] = out.detach()
            return fn
        for lyr in model.model.layers:
            handles.append(lyr.register_forward_hook(mk_post()))

    try:
        out = model.model(input_ids=input_ids, attention_mask=attention_mask, use_cache=False)
        final_h = out.last_hidden_state.detach()
    finally:
        for h in handles:
            h.remove()

    assert visit_ctr["i"] == total_visits, f"Expected {total_visits} visits, saw {visit_ctr['i']}"
    feats = [captured[v] for v in tap_visits[:-1]] + [final_h]
    return final_h, torch.cat(feats, dim=-1)

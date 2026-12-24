#!/usr/bin/env python3
"""Direction 3 Models: Qwen3.5-2B-Base (Native 3:1 GDN+FullAttn Hybrid) wrappers.

Supports 7 controlled arms:
  - stock_zs                  : untouched 24-layer Qwen3.5-2B-Base
  - nonloop_24                : standard continued training (24 visits)
  - param_matched_res         : 24 visits + zero-init low-rank residual MLP matching LoopBridge params
  - compute_matched_twin_28   : 24 base + 4 independent cloned layers [8..11] (28 visits, non-looped)
  - short_core_4_indep        : 4-layer core [8..11], R=2 (28 visits), independent per-pass state
  - short_core_8_indep        : 8-layer core [8..15], R=2 (32 visits), independent per-pass state
  - short_core_4_bounded_write: 4-layer core [8..11], R=2 (28 visits), shared-read / bounded-write workspace
                                (0 extra persistent KV/GDN/conv state bytes at inference!)

All extra modules (LoopBridge / residual / twin) use exact zero-init exit gating (`tanh(alpha_merge)`)
so step 0 matches stock Qwen3.5-2B-Base bit-exact (`max_abs_logits_diff == 0.0`) while maintaining
non-zero gradients on `alpha_merge`.
"""
import copy
import json
import math
import pathlib

import torch
import torch.nn as nn
import torch.nn.functional as F
from safetensors.torch import load_file
from transformers.models.qwen3_5 import modeling_qwen3_5 as M
from transformers.models.qwen3_5.configuration_qwen3_5 import Qwen3_5TextConfig


class LoopBridge(nn.Module):
    """Low-rank bridge mapping (anchor a, pass-1 exit h1) -> pass-2 input u, plus zero-init exit merge."""

    def __init__(self, hidden_size: int = 2048, rank: int = 256, eps: float = 1e-6):
        super().__init__()
        self.norm = nn.RMSNorm(hidden_size, eps=eps)
        self.down = nn.Linear(hidden_size, rank, bias=False)
        self.up = nn.Linear(rank, hidden_size, bias=False)
        self.alpha_merge = nn.Parameter(torch.zeros(hidden_size))
        nn.init.normal_(self.down.weight, std=0.02)
        nn.init.normal_(self.up.weight, std=0.01)

    def bridge_input(self, a: torch.Tensor, h1: torch.Tensor) -> torch.Tensor:
        return a + self.up(F.silu(self.down(self.norm(h1))))

    def residual_out(self, h1: torch.Tensor) -> torch.Tensor:
        return h1 + torch.tanh(self.alpha_merge).to(h1.dtype) * self.up(F.silu(self.down(self.norm(h1))))

    def merge(self, h1: torch.Tensor, h2: torch.Tensor) -> torch.Tensor:
        return h1 + torch.tanh(self.alpha_merge).to(h1.dtype) * (h2 - h1)


def _gdn_l2norm(x: torch.Tensor, dim: int = -1, eps: float = 1e-6) -> torch.Tensor:
    return x * torch.rsqrt((x * x).sum(dim=dim, keepdim=True) + eps)


def gdn_pass1_capture(mod: M.Qwen3_5GatedDeltaNet, hidden_states: torch.Tensor, attention_mask: torch.Tensor | None = None, capture_pre: bool = True):
    """Exact Qwen3_5GatedDeltaNet forward that ALSO returns pre-token recurrent states S_{t-1} and raw conv input."""
    hs = M.apply_mask_to_padding_states(hidden_states, attention_mask)
    B, L, _ = hs.shape
    mixed_qkv_raw = mod.in_proj_qkv(hs).transpose(1, 2)  # (B, C, L)
    z = mod.in_proj_z(hs).reshape(B, L, -1, mod.head_v_dim)
    b = mod.in_proj_b(hs)
    a = mod.in_proj_a(hs)

    # Exact causal conv1d (matching F.conv1d / causal_conv1d_fn with silu)
    w = mod.conv1d.weight.squeeze(1)  # (C, K)
    K = mod.conv_kernel_size
    padded = F.pad(mixed_qkv_raw, (K - 1, 0))
    mixed_qkv = F.conv1d(padded, mod.conv1d.weight, mod.conv1d.bias, groups=mixed_qkv_raw.shape[1])
    if mod.activation in ("silu", "swish"):
        mixed_qkv = F.silu(mixed_qkv)
    mixed_qkv = mixed_qkv.transpose(1, 2)  # (B, L, C)

    q, k, v = torch.split(mixed_qkv, [mod.key_dim, mod.key_dim, mod.value_dim], dim=-1)
    q = q.reshape(B, L, -1, mod.head_k_dim)
    k = k.reshape(B, L, -1, mod.head_k_dim)
    v = v.reshape(B, L, -1, mod.head_v_dim)

    beta = b.sigmoid()
    g = -mod.A_log.float().exp() * F.softplus(a.float() + mod.dt_bias)

    # Exact gated delta rule in FP32, storing pre-token state S_{t-1}
    n_k, n_v = k.shape[2], v.shape[2]
    if n_k != n_v:
        q = q.repeat_interleave(n_v // n_k, dim=2)
        k = k.repeat_interleave(n_v // n_k, dim=2)
    qf = _gdn_l2norm(q.float(), dim=-1) / (mod.head_k_dim ** 0.5)
    kf = _gdn_l2norm(k.float(), dim=-1)
    vf = v.float()
    bf = beta.float()
    gf = g.float()

    # Maintain S in FP32; store pre-token S_{t-1} in same dtype as hs (bf16 during train, fp32 during fp32 Gate0)
    store_dtype = hs.dtype
    S = torch.zeros((B, n_v, mod.head_k_dim, mod.head_v_dim), dtype=torch.float32, device=hs.device)
    pre_states = [] if capture_pre else None
    outs = []
    for t in range(L):
        if capture_pre:
            pre_states.append(S.to(store_dtype))
        dec = gf[:, t].exp()[..., None, None]
        S = S * dec
        k_t = kf[:, t]
        v_t = vf[:, t]
        kv_mem = (S * k_t.unsqueeze(-1)).sum(dim=-2)
        delta = (v_t - kv_mem) * bf[:, t].unsqueeze(-1)
        S = S + k_t.unsqueeze(-1) * delta.unsqueeze(-2)
        outs.append((S * qf[:, t].unsqueeze(-1)).sum(dim=-2))
    core_out = torch.stack(outs, dim=1).to(hs.dtype)
    pre_states_t = torch.stack(pre_states, dim=1) if capture_pre else None  # (B, L, Hv, dk, dv)

    core_out = mod.norm(core_out.reshape(-1, mod.head_v_dim), z.reshape(-1, mod.head_v_dim)).reshape(B, L, -1)
    out = mod.out_proj(core_out)
    return out, dict(conv_raw=mixed_qkv_raw, pre_states=pre_states_t, final_state=S)


def gdn_pass2_bounded_write(mod: M.Qwen3_5GatedDeltaNet, hidden_states: torch.Tensor, p1_state: dict, attention_mask: torch.Tensor | None = None):
    """Pass-2 GDN strictly reading committed Pass-1 conv history & S_{t-1} — 100% PARALLEL over L, zero state overwrite!"""
    hs = M.apply_mask_to_padding_states(hidden_states, attention_mask)
    B, L, _ = hs.shape
    x_raw = mod.in_proj_qkv(hs).transpose(1, 2)  # (B, C, L)
    z = mod.in_proj_z(hs).reshape(B, L, -1, mod.head_v_dim)
    b = mod.in_proj_b(hs)
    a = mod.in_proj_a(hs)

    # Build conv window per token t: [p1[t-3], p1[t-2], p1[t-1], p2[t]]
    K = mod.conv_kernel_size
    assert K == 4, f"Expected conv_kernel_size=4, got {K}"
    h1 = p1_state["conv_raw"]  # (B, C, L)
    w = mod.conv1d.weight.squeeze(1)  # (C, 4) -> w[:,0]=t-3, w[:,1]=t-2, w[:,2]=t-1, w[:,3]=t
    h1_pad = F.pad(h1, (K - 1, 0))  # (B, C, L + 3)
    # h1_pad[:, :, t + j] is h1[t - (3 - j)]
    mixed_qkv = (
        w[:, 0].view(1, -1, 1) * h1_pad[:, :, 0:L]
        + w[:, 1].view(1, -1, 1) * h1_pad[:, :, 1 : L + 1]
        + w[:, 2].view(1, -1, 1) * h1_pad[:, :, 2 : L + 2]
        + w[:, 3].view(1, -1, 1) * x_raw
    )
    if mod.conv1d.bias is not None:
        mixed_qkv = mixed_qkv + mod.conv1d.bias.view(1, -1, 1)
    if mod.activation in ("silu", "swish"):
        mixed_qkv = F.silu(mixed_qkv)
    mixed_qkv = mixed_qkv.transpose(1, 2)  # (B, L, C)

    q, k, v = torch.split(mixed_qkv, [mod.key_dim, mod.key_dim, mod.value_dim], dim=-1)
    q = q.reshape(B, L, -1, mod.head_k_dim)
    k = k.reshape(B, L, -1, mod.head_k_dim)
    v = v.reshape(B, L, -1, mod.head_v_dim)
    n_k, n_v = k.shape[2], v.shape[2]
    if n_k != n_v:
        q = q.repeat_interleave(n_v // n_k, dim=2)
        k = k.repeat_interleave(n_v // n_k, dim=2)

    qf = _gdn_l2norm(q.float(), dim=-1) / (mod.head_k_dim ** 0.5)  # (B, L, Hv, dk)
    kf = _gdn_l2norm(k.float(), dim=-1)  # (B, L, Hv, dk)
    vf = v.float()  # (B, L, Hv, dv)
    bf = b.sigmoid().float()  # (B, L, Hv)
    dec = (-mod.A_log.float().exp() * F.softplus(a.float() + mod.dt_bias)).exp()  # (B, L, Hv)

    # Algebraically fused parallel read of S_{t-1}^{(1)} with single temporary token-local delta update:
    #   S_dec = dec_t * S_{t-1}
    #   kv_mem = k_t^T @ S_dec = dec_t * (k_t^T @ S_{t-1})
    #   delta  = beta_t * (v_t - kv_mem)
    #   y_t    = q_t^T @ (S_dec + k_t delta^T) = dec_t * (q_t^T @ S_{t-1}) + (q_t . k_t) * delta
    S_prev = p1_state["pre_states"]  # (B, L, Hv, dk, dv) kept in native dtype; cast per chunk!
    # Use chunked execution over L to keep peak temp tiny!
    outs = []
    step_c = 64
    for s0 in range(0, L, step_c):
        s1 = min(L, s0 + step_c)
        Sp = S_prev[:, s0:s1].float()
        k_c = kf[:, s0:s1]
        q_c = qf[:, s0:s1]
        v_c = vf[:, s0:s1]
        d_c = dec[:, s0:s1].unsqueeze(-1)
        b_c = bf[:, s0:s1].unsqueeze(-1)
        # (B, C, Hv, dv)
        kS = torch.einsum("blhk,blhkv->blhv", k_c, Sp)
        qS = torch.einsum("blhk,blhkv->blhv", q_c, Sp)
        kv_mem = d_c * kS
        delta = (v_c - kv_mem) * b_c
        qk = (q_c * k_c).sum(dim=-1, keepdim=True)
        outs.append(d_c * qS + qk * delta)
    core_out = torch.cat(outs, dim=1).to(hs.dtype)
    core_out = mod.norm(core_out.reshape(-1, mod.head_v_dim), z.reshape(-1, mod.head_v_dim)).reshape(B, L, -1)
    return mod.out_proj(core_out)


def attn_pass1_capture(mod: M.Qwen3_5Attention, hidden_states: torch.Tensor, position_embeddings, attention_mask):
    """Exact Qwen3_5Attention forward returning (output, (k_p1, v_p1))."""
    input_shape = hidden_states.shape[:-1]
    hidden_shape = (*input_shape, -1, mod.head_dim)
    query_states, gate = torch.chunk(mod.q_proj(hidden_states).view(*input_shape, -1, mod.head_dim * 2), 2, dim=-1)
    gate = gate.reshape(*input_shape, -1)
    q = mod.q_norm(query_states.view(hidden_shape)).transpose(1, 2)
    k = mod.k_norm(mod.k_proj(hidden_states).view(hidden_shape)).transpose(1, 2)
    v = mod.v_proj(hidden_states).view(hidden_shape).transpose(1, 2)
    cos, sin = position_embeddings
    q, k = M.apply_rotary_pos_emb(q, k, cos, sin)
    # Explicit causal + padding mask for exactness
    B, _, L, _ = q.shape
    kg = k.repeat_interleave(mod.num_key_value_groups, dim=1)
    vg = v.repeat_interleave(mod.num_key_value_groups, dim=1)
    scores = torch.matmul(q.float(), kg.float().transpose(-2, -1)) * mod.scaling
    causal = torch.tril(torch.ones((L, L), device=q.device, dtype=torch.bool))
    scores = scores.masked_fill(~causal[None, None, :, :], float("-inf"))
    if attention_mask is not None:
        # attention_mask: (B, L) 1=valid, 0=pad
        k_valid = attention_mask.bool()[:, None, None, :]
        # Avoid all -inf on padded query rows (keep diagonal valid for safe softmax)
        safe_mask = k_valid | torch.eye(L, device=q.device, dtype=torch.bool)[None, None, :, :]
        scores = scores.masked_fill(~safe_mask, float("-inf"))
    probs = F.softmax(scores, dim=-1).to(vg.dtype)
    attn_out = torch.matmul(probs, vg).transpose(1, 2).reshape(*input_shape, -1).contiguous()
    attn_out = attn_out * torch.sigmoid(gate)
    return mod.o_proj(attn_out), (k, v)


def attn_pass2_bounded_write(mod: M.Qwen3_5Attention, hidden_states: torch.Tensor, position_embeddings, p1_kv, attention_mask):
    """Pass-2 FullAttn strictly reading committed K_{<t}^{(1)}, V_{<t}^{(1)} + self (K_t^{(2)}, V_t^{(2)})."""
    input_shape = hidden_states.shape[:-1]
    hidden_shape = (*input_shape, -1, mod.head_dim)
    query_states, gate = torch.chunk(mod.q_proj(hidden_states).view(*input_shape, -1, mod.head_dim * 2), 2, dim=-1)
    gate = gate.reshape(*input_shape, -1)
    q = mod.q_norm(query_states.view(hidden_shape)).transpose(1, 2)
    k2 = mod.k_norm(mod.k_proj(hidden_states).view(hidden_shape)).transpose(1, 2)
    v2 = mod.v_proj(hidden_states).view(hidden_shape).transpose(1, 2)
    cos, sin = position_embeddings
    q, k2 = M.apply_rotary_pos_emb(q, k2, cos, sin)
    k1, v1 = p1_kv
    B, _, L, _ = q.shape
    k1g = k1.repeat_interleave(mod.num_key_value_groups, dim=1)
    v1g = v1.repeat_interleave(mod.num_key_value_groups, dim=1)
    k2g = k2.repeat_interleave(mod.num_key_value_groups, dim=1)
    v2g = v2.repeat_interleave(mod.num_key_value_groups, dim=1)

    # Strictly past Pass-1 keys (j < t) + self Pass-2 key (j == t)
    scores_p1 = torch.matmul(q.float(), k1g.float().transpose(-2, -1)) * mod.scaling  # (B, H, L, L)
    strict_causal = torch.tril(torch.ones((L, L), device=q.device, dtype=torch.bool), diagonal=-1)
    scores_p1 = scores_p1.masked_fill(~strict_causal[None, None, :, :], float("-inf"))
    if attention_mask is not None:
        scores_p1 = scores_p1.masked_fill(~attention_mask.bool()[:, None, None, :], float("-inf"))
    scores_self = (q.float() * k2g.float()).sum(dim=-1, keepdim=True) * mod.scaling  # (B, H, L, 1)

    all_scores = torch.cat([scores_p1, scores_self], dim=-1)  # (B, H, L, L+1)
    probs = F.softmax(all_scores, dim=-1).to(v1g.dtype)
    probs_p1 = probs[..., :L]
    probs_self = probs[..., L:]
    attn_out = torch.matmul(probs_p1, v1g) + probs_self * v2g
    attn_out = attn_out.transpose(1, 2).reshape(*input_shape, -1).contiguous()
    attn_out = attn_out * torch.sigmoid(gate)
    return mod.o_proj(attn_out)


def decoder_layer_pass1_capture(layer: M.Qwen3_5DecoderLayer, h, pos_emb, am_2d, capture_pre: bool = True):
    res = h
    hn = layer.input_layernorm(h)
    if layer.block_type == "linear_attention":
        ao, state = gdn_pass1_capture(layer.linear_attn, hn, am_2d, capture_pre=capture_pre)
    else:
        ao, state = attn_pass1_capture(layer.self_attn, hn, pos_emb, am_2d)
    h = res + ao
    res = h
    h = res + layer.mlp(layer.post_attention_layernorm(h))
    return h, state


def decoder_layer_pass2_bw(layer: M.Qwen3_5DecoderLayer, h, pos_emb, p1_state, am_2d):
    res = h
    hn = layer.input_layernorm(h)
    if layer.block_type == "linear_attention":
        ao = gdn_pass2_bounded_write(layer.linear_attn, hn, p1_state, am_2d)
    else:
        ao = attn_pass2_bounded_write(layer.self_attn, hn, pos_emb, p1_state, am_2d)
    h = res + ao
    res = h
    h = res + layer.mlp(layer.post_attention_layernorm(h))
    return h


class HybridLoopModel(nn.Module):
    """Wraps Qwen3_5TextModel with configurable topology for Direction 3."""

    def __init__(self, model_dir: str, arm: str, dtype=torch.bfloat16, device="cuda", grad_ckpt: bool = False):
        super().__init__()
        self.arm = arm
        self.grad_ckpt = grad_ckpt
        p = pathlib.Path(model_dir)
        cfg = json.loads((p / "config.json").read_text())
        tc = dict(cfg["text_config"])
        tc["_attn_implementation"] = "eager"  # matches our explicit mask semantics cleanly
        self.tcfg = Qwen3_5TextConfig(**tc)
        with torch.device("cpu"):
            self.backbone = M.Qwen3_5TextModel(self.tcfg)
        # Load text weights only (strip model.language_model. prefix)
        sd_raw = load_file(str(p / "model.safetensors-00001-of-00001.safetensors"), device="cpu")
        sd = {}
        for k, v in sd_raw.items():
            if k.startswith("model.language_model."):
                sd[k[len("model.language_model."):]] = v
        del sd_raw
        missing, unexpected = self.backbone.load_state_dict(sd, strict=True)
        assert not missing and not unexpected, f"missing={missing} unexpected={unexpected}"
        del sd
        self.backbone.to(dtype=dtype)

        H = self.tcfg.hidden_size
        self.core_start = 8
        self.core_end = 16 if arm == "short_core_8_indep" else 12
        self.bridge = None
        self.twin_layers = None
        if arm in ("param_matched_res", "compute_matched_twin_28", "short_core_4_indep", "short_core_8_indep", "short_core_4_bounded_write"):
            self.bridge = LoopBridge(H, rank=256, eps=self.tcfg.rms_norm_eps).to(dtype=dtype)
        if arm == "compute_matched_twin_28":
            self.twin_layers = nn.ModuleList([copy.deepcopy(self.backbone.layers[i]) for i in range(self.core_start, self.core_end)])

        self.to(device=device)

    def _prep_pos_and_masks(self, input_ids: torch.Tensor, attention_mask: torch.Tensor | None):
        B, L = input_ids.shape
        device = input_ids.device
        pos_2d = torch.arange(L, device=device).unsqueeze(0).expand(B, L)
        pos_3d = pos_2d.unsqueeze(0).expand(3, B, L)
        pos_emb = self.backbone.rotary_emb(torch.empty((B, L, self.tcfg.hidden_size), device=device, dtype=self.backbone.embed_tokens.weight.dtype), pos_3d)
        # Mask mapping matching Qwen3_5TextModel
        mask_kwargs = dict(
            config=self.tcfg,
            inputs_embeds=torch.empty((B, L, self.tcfg.hidden_size), device=device, dtype=self.backbone.embed_tokens.weight.dtype),
            attention_mask=attention_mask,
            cache=None,
            position_ids=pos_2d,
        )
        mask_map = {
            "full_attention": M.create_causal_mask(**mask_kwargs),
            "linear_attention": M.create_recurrent_attention_mask(**mask_kwargs),
        }
        return pos_3d, pos_emb, mask_map

    def _run_layer_std(self, lyr, h, pos_emb, pos_3d, mask_map):
        if self.grad_ckpt and self.training and h.requires_grad:
            am = mask_map[lyr.block_type]
            return torch.utils.checkpoint.checkpoint(
                lambda x: lyr(hidden_states=x, position_embeddings=pos_emb, attention_mask=am, position_ids=pos_3d, cache=None),
                h,
                use_reentrant=False,
            )
        return lyr(
            hidden_states=h,
            position_embeddings=pos_emb,
            attention_mask=mask_map[lyr.block_type],
            position_ids=pos_3d,
            cache=None,
        )

    def forward_hidden(self, input_ids: torch.Tensor, attention_mask: torch.Tensor | None = None, intervene: str = "none"):
        """intervene in {'none', 'zero_p2', 'mismatch_state'}."""
        h = self.backbone.embed_tokens(input_ids)
        pos_3d, pos_emb, mask_map = self._prep_pos_and_masks(input_ids, attention_mask)
        layers = self.backbone.layers

        if self.arm in ("stock_zs", "nonloop_24"):
            for lyr in layers:
                h = self._run_layer_std(lyr, h, pos_emb, pos_3d, mask_map)
            return self.backbone.norm(h)

        # Prelude: layers[0..core_start-1]
        for i in range(self.core_start):
            h = self._run_layer_std(layers[i], h, pos_emb, pos_3d, mask_map)
        a = h

        if self.arm == "param_matched_res":
            for i in range(self.core_start, self.core_end):
                h = self._run_layer_std(layers[i], h, pos_emb, pos_3d, mask_map)
            h = self.bridge.residual_out(h)
            for i in range(self.core_end, len(layers)):
                h = self._run_layer_std(layers[i], h, pos_emb, pos_3d, mask_map)
            return self.backbone.norm(h)

        # Core Pass 1
        p1_states = []
        if self.arm == "short_core_4_bounded_write":
            cap_pre = (intervene != "zero_p2")
            for i in range(self.core_start, self.core_end):
                h, st = decoder_layer_pass1_capture(layers[i], h, pos_emb, attention_mask, capture_pre=cap_pre)
                p1_states.append(st)
        else:
            for i in range(self.core_start, self.core_end):
                h = self._run_layer_std(layers[i], h, pos_emb, pos_3d, mask_map)
        h1 = h

        if intervene == "zero_p2":
            h_core_out = h1
        else:
            if intervene == "mismatch_state":
                # Cyclic shift across batch + match per-token L2 norm to original h1
                h1_src = torch.roll(h1, shifts=1, dims=0)
                n_orig = h1.float().norm(dim=-1, keepdim=True)
                n_src = h1_src.float().norm(dim=-1, keepdim=True).clamp_min(1e-6)
                h1_bridge = (h1_src.float() * (n_orig / n_src)).to(h1.dtype)
            else:
                h1_bridge = h1

            u = self.bridge.bridge_input(a, h1_bridge)
            h2 = u
            if self.arm == "compute_matched_twin_28":
                for lyr in self.twin_layers:
                    h2 = self._run_layer_std(lyr, h2, pos_emb, pos_3d, mask_map)
            elif self.arm == "short_core_4_bounded_write":
                for lyr, st in zip(layers[self.core_start : self.core_end], p1_states):
                    h2 = decoder_layer_pass2_bw(lyr, h2, pos_emb, st, attention_mask)
            else:
                for i in range(self.core_start, self.core_end):
                    h2 = self._run_layer_std(layers[i], h2, pos_emb, pos_3d, mask_map)
            h_core_out = self.bridge.merge(h1, h2)

        h = h_core_out
        for i in range(self.core_end, len(layers)):
            h = self._run_layer_std(layers[i], h, pos_emb, pos_3d, mask_map)
        return self.backbone.norm(h)

    def forward(self, input_ids: torch.Tensor, attention_mask: torch.Tensor | None = None, intervene: str = "none"):
        h = self.forward_hidden(input_ids, attention_mask=attention_mask, intervene=intervene)
        return F.linear(h, self.backbone.embed_tokens.weight)

    def forward_bw_incremental(self, input_ids: torch.Tensor):
        """Token-by-token reference autoregressive forward for short_core_4_bounded_write Gate 0 proof!
        Maintains ONLY Pass-1 persistent KV/GDN/conv state and strictly discards Pass-2 temporary state each step.
        """
        assert self.arm == "short_core_4_bounded_write"
        B, L = input_ids.shape
        device = input_ids.device
        dtype = self.backbone.embed_tokens.weight.dtype
        layers = self.backbone.layers

        # Maintain per-layer Pass-1 states
        p1_cache = {}
        outs = []
        for t in range(L):
            tok = input_ids[:, t : t + 1]  # (B, 1)
            pos_2d = torch.full((B, 1), t, device=device, dtype=torch.long)
            pos_3d = pos_2d.unsqueeze(0).expand(3, B, 1)
            h = self.backbone.embed_tokens(tok)
            pos_emb = self.backbone.rotary_emb(h, pos_3d)
            cos, sin = pos_emb

            # Helper for single-step layer using ONLY Pass-1 persistent state
            def step_layer(li, lyr, x, read_only=False):
                res = x
                hn = lyr.input_layernorm(x)
                if lyr.block_type == "linear_attention":
                    m = lyr.linear_attn
                    K = m.conv_kernel_size
                    st = p1_cache.get(li)
                    prev_conv = torch.zeros((B, m.conv1d.weight.shape[0], K - 1), device=device, dtype=dtype) if st is None else st["conv"]
                    prev_S = torch.zeros((B, m.num_v_heads, m.head_k_dim, m.head_v_dim), device=device, dtype=torch.float32) if st is None else st["S"]
                    x_raw = m.in_proj_qkv(hn).transpose(1, 2)  # (B, C, 1)
                    z = m.in_proj_z(hn).reshape(B, 1, -1, m.head_v_dim)
                    b = m.in_proj_b(hn); a = m.in_proj_a(hn)
                    win = torch.cat([prev_conv, x_raw], dim=-1)  # (B, C, K)
                    w = m.conv1d.weight.squeeze(1)
                    mq = (win * w.unsqueeze(0)).sum(dim=-1, keepdim=True)
                    if m.conv1d.bias is not None:
                        mq = mq + m.conv1d.bias.view(1, -1, 1)
                    if m.activation in ("silu", "swish"):
                        mq = F.silu(mq)
                    mq = mq.transpose(1, 2)
                    q, k, v = torch.split(mq, [m.key_dim, m.key_dim, m.value_dim], dim=-1)
                    q = q.reshape(B, 1, -1, m.head_k_dim); k = k.reshape(B, 1, -1, m.head_k_dim); v = v.reshape(B, 1, -1, m.head_v_dim)
                    if k.shape[2] != v.shape[2]:
                        q = q.repeat_interleave(v.shape[2] // k.shape[2], dim=2)
                        k = k.repeat_interleave(v.shape[2] // k.shape[2], dim=2)
                    qf = _gdn_l2norm(q.float(), dim=-1) / (m.head_k_dim ** 0.5)
                    kf = _gdn_l2norm(k.float(), dim=-1)
                    dec = (-m.A_log.float().exp() * F.softplus(a.float() + m.dt_bias)).exp()[..., None, None]
                    S_new = prev_S * dec[:, 0]
                    kv_mem = (S_new * kf[:, 0].unsqueeze(-1)).sum(dim=-2)
                    delta = (v.float()[:, 0] - kv_mem) * b.sigmoid().float()[:, 0].unsqueeze(-1)
                    S_new = S_new + kf[:, 0].unsqueeze(-1) * delta.unsqueeze(-2)
                    y = (S_new * qf[:, 0].unsqueeze(-1)).sum(dim=-2).unsqueeze(1).to(dtype)
                    if not read_only:
                        p1_cache[li] = dict(conv=win[:, :, 1:].detach(), S=S_new.detach())
                    y = m.norm(y.reshape(-1, m.head_v_dim), z.reshape(-1, m.head_v_dim)).reshape(B, 1, -1)
                    ao = m.out_proj(y)
                else:
                    m = lyr.self_attn
                    qg = m.q_proj(hn).view(B, 1, -1, m.head_dim * 2)
                    q, gate = torch.chunk(qg, 2, dim=-1)
                    gate = gate.reshape(B, 1, -1)
                    q = m.q_norm(q).transpose(1, 2)
                    k = m.k_norm(m.k_proj(hn).view(B, 1, -1, m.head_dim)).transpose(1, 2)
                    v = m.v_proj(hn).view(B, 1, -1, m.head_dim).transpose(1, 2)
                    q, k = M.apply_rotary_pos_emb(q, k, cos, sin)
                    st = p1_cache.get(li)
                    if st is None:
                        ka, va = k, v
                    else:
                        ka = torch.cat([st["k"], k], dim=2)
                        va = torch.cat([st["v"], v], dim=2)
                    if not read_only:
                        p1_cache[li] = dict(k=ka.detach(), v=va.detach())
                    kg = ka.repeat_interleave(m.num_key_value_groups, dim=1)
                    vg = va.repeat_interleave(m.num_key_value_groups, dim=1)
                    sc = torch.matmul(q.float(), kg.float().transpose(-2, -1)) * m.scaling
                    pr = F.softmax(sc, dim=-1).to(vg.dtype)
                    ao = torch.matmul(pr, vg).transpose(1, 2).reshape(B, 1, -1).contiguous()
                    ao = m.o_proj(ao * torch.sigmoid(gate))
                x = res + ao
                return x + lyr.mlp(lyr.post_attention_layernorm(x))

            for i in range(self.core_start):
                h = step_layer(i, layers[i], h, read_only=False)
            a = h
            # Snapshot Pass-1 pre-state for core layers BEFORE Pass 1 writes
            saved_core = {i: p1_cache.get(i) for i in range(self.core_start, self.core_end)}
            for i in range(self.core_start, self.core_end):
                h = step_layer(i, layers[i], h, read_only=False)
            h1 = h
            # Temporarily swap in pre-token Pass-1 cache so Pass 2 sees S_{t-1}^{(1)}, K_{<t}^{(1)}!
            post_core = {i: p1_cache[i] for i in range(self.core_start, self.core_end)}
            for i in range(self.core_start, self.core_end):
                if saved_core[i] is None:
                    p1_cache.pop(i, None)
                else:
                    p1_cache[i] = saved_core[i]
            h2 = self.bridge.bridge_input(a, h1)
            for i in range(self.core_start, self.core_end):
                h2 = step_layer(i, layers[i], h2, read_only=True)  # STRICTLY read-only!
            # Restore Pass-1 committed state (Pass 2 discarded!)
            for i in range(self.core_start, self.core_end):
                p1_cache[i] = post_core[i]
            h = self.bridge.merge(h1, h2)
            for i in range(self.core_end, len(layers)):
                h = step_layer(i, layers[i], h, read_only=False)
            outs.append(self.backbone.norm(h))
        return F.linear(torch.cat(outs, dim=1), self.backbone.embed_tokens.weight)

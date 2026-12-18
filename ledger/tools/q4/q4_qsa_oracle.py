"""Q4-07 fixture: transformers Qwen4MoeTextAttention (QSA: indexer selection + gated attention) on a tiny configuration
with seeded random weights, float32 eager attention, no cache, positions 0..T-1.

Release structure kept: compress ratio 4, 4 indexer heads and 1 indexer key head, GQA with consecutive query heads
sharing a KV head, partial RoPE (the first half here, a quarter in the release), gated output. The token budget is 8
(2 blocks), so selection drops blocks from query 12 on; T = 27 leaves an incomplete tail for every query whose
position + 1 is not a multiple of 4. The script records each query's selected token set and the block scores at the
top-k boundary, and stops if two scores tie there (the choice would be implementation-defined).
usage: python -I q4_qsa_oracle.py OUT.json
"""
import hashlib, inspect, json, math, sys, types
import torch
from transformers.models.qwen4_moe import modeling_qwen4_moe as m

out_path = sys.argv[1]
seed = 20261206
for attempt in range(20):
    torch.manual_seed(seed + attempt)
    cfg = types.SimpleNamespace(hidden_size=16, head_dim=8, num_attention_heads=4, num_key_value_heads=2, attention_dropout=0.0,
                                attention_bias=False, rms_norm_eps=1e-6, indexer_n_heads=4, indexer_kv_heads=1, indexer_head_dim=8,
                                indexer_budget=8, indexer_compress_ratio=4, max_position_embeddings=4096, _attn_implementation="eager",
                                rope_parameters={"rope_type": "default", "rope_theta": 10000.0, "partial_rotary_factor": 0.5,
                                                 "mrope_section": [11, 11, 10]})
    attn = m.Qwen4MoeTextAttention(cfg, 0)
    rot = m.Qwen4MoeTextRotaryEmbedding(cfg)
    with torch.no_grad():
        for name, p in attn.named_parameters():
            p.normal_(0.0, 0.3 if "norm" in name else 0.5)
    T = 27
    x = torch.randn(1, T, 16)
    pos = torch.arange(T).view(1, 1, -1).expand(3, 1, -1)
    cos, sin = rot(x, pos)
    mask = torch.full((1, 1, T, T), torch.finfo(torch.float32).min).triu(1)
    with torch.no_grad():
        sel = attn.indexer(x, (cos, sin), mask, None)[0, 0]
        out = attn(x, (cos, sin), mask, None)[0][0]
        # Block scores, recomputed the way _select_tokens does, to check the top-k boundary for ties.
        ix = attn.indexer
        qk = ix.index_qk_proj(x)[0]
        q = ix.q_layernorm(qk[:, :32].reshape(T, 4, 8))
        q = m.apply_rotary_pos_emb(q.unsqueeze(0), cos=cos, sin=sin, unsqueeze_dim=2)[0]
        rk = qk[:, 32:]
        gaps = []
        for p in range(T):
            nb = (p + 1) // 4
            if nb <= 2:
                continue
            pooled = ix.k_layernorm(rk[: nb * 4].reshape(nb, 4, 8).mean(1))
            starts = torch.arange(nb) * 4
            kb = m.apply_rotary_pos_emb(pooled.unsqueeze(1), cos=cos[0, starts], sin=sin[0, starts]).squeeze(1)
            sc = (torch.relu(q[p] @ kb.T).sum(0) / math.sqrt(8)).sort(descending=True).values
            gaps.append(float(sc[1] - sc[2]))
    if min(gaps) > 1e-4:
        break
else:
    sys.exit("every seed tied at the top-k boundary")
flat = lambda t: [float(v) for v in t.detach().reshape(-1).tolist()]
src = inspect.getsource(m).encode()
res = {
    "source": "transformers 4906c77ca06737ecc56649c731cf105848224877 Qwen4MoeTextAttention, Qwen4MoeTextQSAIndexer",
    "modeling_sha256": hashlib.sha256(src).hexdigest(),
    "seed": seed + attempt,
    "config": {k: v for k, v in vars(cfg).items() if not k.startswith("_")},
    "q_proj": flat(attn.q_proj.weight), "k_proj": flat(attn.k_proj.weight), "v_proj": flat(attn.v_proj.weight),
    "o_proj": flat(attn.o_proj.weight), "q_norm": flat(attn.q_norm.weight), "k_norm": flat(attn.k_norm.weight),
    "index_qk": flat(ix.index_qk_proj.weight), "index_q_norm": flat(ix.q_layernorm.weight), "index_k_norm": flat(ix.k_layernorm.weight),
    "x": flat(x[0]), "out": flat(out),
    "selected": [torch.nonzero(sel[p]).flatten().tolist() for p in range(T)],
    "min_topk_gap": min(gaps),
}
json.dump(res, open(out_path, "w"), separators=(",", ":"))
print(json.dumps({"seed": res["seed"], "min_topk_gap": res["min_topk_gap"], "selected_26": res["selected"][26],
                  "selected_13": res["selected"][13], "bytes": len(json.dumps(res, separators=(",", ":")))}))

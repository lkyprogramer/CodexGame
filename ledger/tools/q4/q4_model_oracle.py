"""Q4-08 fixture: transformers Qwen4MoeForCausalLM on a tiny configuration with seeded random weights, float32, eager
attention, no cache: logits of every position, each decoder layer's output streams, and each QSA layer's kept positions.

The configuration validates as a real Qwen4MoeTextConfig. Layers: GDN, GDN (with PLE, ple_layer_ids [2]), GDN, QSA,
GDN, QSA, the release's 3:1 pattern cut short. Release structure kept as in the module fixtures; MoE with 8 experts,
top-2, renormalised, plus the sigmoid-gated shared expert; separate lm_head (tie_word_embeddings false).
Tensors (parameters, logits, layer outputs) go to OUT.bin as little-endian float32, indexed by OUT.json.
usage: python -I q4_model_oracle.py OUT (writes OUT.json and OUT.bin)
"""
import hashlib, inspect, json, math, sys
import torch
from transformers.models.qwen4_moe import modeling_qwen4_moe as m
from transformers.models.qwen4_moe.configuration_qwen4_moe import Qwen4MoeTextConfig

out_path = sys.argv[1]
torch.manual_seed(20261207)
EOS = 7
layer_types = ["linear_attention", "linear_attention", "linear_attention", "indexed_attention", "linear_attention", "indexed_attention"]
cfg = Qwen4MoeTextConfig(
    vocab_size=40, hidden_size=16, num_hidden_layers=6, layer_types=layer_types, head_dim=8, num_attention_heads=4,
    num_key_value_heads=2, linear_num_key_heads=2, linear_num_value_heads=4, linear_key_head_dim=8, linear_value_head_dim=6,
    linear_conv_kernel_dim=4, hc_count=4, hc_lowrank=6, ple_layer_ids=[2], ngram_size=3, heads_per_ngram=2, ple_embed_dim=12,
    ple_conv_kernel_size=4, ngram_vocab_size_base=31, make_ngram_vocab_size_divisible_by=8, eos_token_id=EOS, pad_token_id=None,
    num_experts=8, num_experts_per_tok=2, moe_intermediate_size=8, shared_expert_intermediate_size=12, norm_topk_prob=True,
    indexer_n_heads=4, indexer_kv_heads=1, indexer_head_dim=8, indexer_budget=8, indexer_compress_ratio=4,
    rope_parameters={"rope_type": "default", "rope_theta": 10000.0, "partial_rotary_factor": 0.5, "mrope_section": [11, 11, 10]},
    output_gate_type="sigmoid", hidden_act="silu", rms_norm_eps=1e-6, max_position_embeddings=4096, tie_word_embeddings=False,
    attention_bias=False, attention_dropout=0.0)
cfg._attn_implementation = "eager"
model = m.Qwen4MoeForCausalLM(cfg).eval()
with torch.no_grad():
    for name, p in model.named_parameters():
        if name.endswith("A_log"):
            p.copy_(torch.log(torch.empty_like(p).uniform_(0.05, 4.0)))
        elif name.endswith("dt_bias"):
            p.normal_(0.0, 1.0)
        elif "norm" in name and p.dim() == 1:
            p.normal_(0.0, 0.2)
        elif name.endswith("embed_tokens.weight") or name.endswith("ngram_embedding.weight"):
            p.normal_(0.0, 1.0)
        else:
            p.normal_(0.0, 1.0 / math.sqrt(p.shape[-1]))
T = 27
toks = [3, 39, 0, 12, 12, EOS, 5, 30, 2, 2, 17, EOS, EOS, 8, 1, 33, 9, 9, 9, 21, 4, 38, 15, 6, 6, 11, 2]
assert len(toks) == T
outs, kept = {}, {}
for i, layer in enumerate(model.model.layers):
    layer.register_forward_hook(lambda mod, a, o, i=i: outs.__setitem__(i, o))
    if hasattr(layer, "self_attn"):
        layer.self_attn.indexer.register_forward_hook(lambda mod, a, o, i=i: kept.__setitem__(i, o))
with torch.no_grad():
    logits = model(input_ids=torch.tensor([toks])).logits[0]
blob, index = bytearray(), {}


def put(name, t):
    a = t.detach().to(torch.float32).contiguous().reshape(-1)
    index[name] = {"shape": list(t.shape), "offset": len(blob) // 4, "len": a.numel()}
    blob.extend(a.numpy().tobytes() if hasattr(a, "numpy") else b"")


for n, p in model.named_parameters():
    put(n, p)
put("logits", logits)
for i, o in outs.items():
    put("layer_out.%d" % i, o[0])
src = inspect.getsource(m).encode()
res = {
    "source": "transformers 4906c77ca06737ecc56649c731cf105848224877 Qwen4MoeForCausalLM",
    "modeling_sha256": hashlib.sha256(src).hexdigest(),
    "config": {k: v for k, v in cfg.to_dict().items() if isinstance(v, (int, float, str, list, dict, bool, type(None)))},
    "tensors": index,
    "bin_sha256": hashlib.sha256(bytes(blob)).hexdigest(),
    "buffers": {n: b.tolist() for n, b in model.named_buffers() if "ple_embedding" in n},
    "tokens": toks,
    "kept": {str(i): [torch.nonzero(k[0, 0, p]).flatten().tolist() for p in range(T)] for i, k in kept.items()},
}
open(out_path + ".bin", "wb").write(bytes(blob))
json.dump(res, open(out_path + ".json", "w"), separators=(",", ":"))
print(json.dumps({"tensors": len(index), "bin_bytes": len(blob), "numel": sum(p.numel() for p in model.parameters()), "kept_26": {i: v[26] for i, v in res["kept"].items()},
                  "logits_abs_max": float(logits.abs().max()), "json_bytes": len(json.dumps(res, separators=(",", ":")))}))

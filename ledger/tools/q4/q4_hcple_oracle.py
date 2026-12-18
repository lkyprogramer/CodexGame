"""Q4-05 fixture: transformers Qwen4MoeTextGatedResidual (with and without inject weights) and Qwen4MoeTextPLELayer
on a tiny configuration with seeded random weights, float32, no cache (zero conv history, EOS token history).

The release structure is kept where it changes the arithmetic: 4 streams, n-gram size 3 (bigram and trigram heads),
PLE conv kernel 4 with dilation ngram_size, norms scaled by 1 + w; the widths are small so the fixture is a few KB.
Norm weights are random (the trained ones are not zero), so a norm that drops the 1 + w form fails.
usage: python -I q4_hcple_oracle.py OUT.json
"""
import hashlib, inspect, json, sys, types
import torch
from transformers.models.qwen4_moe import modeling_qwen4_moe as m

out_path = sys.argv[1]
torch.manual_seed(20261204)
EOS = 7
cfg = types.SimpleNamespace(hidden_size=8, hc_count=4, hc_lowrank=6, rms_norm_eps=1e-6, ple_embed_dim=12, ple_conv_kernel_size=4,
                            ngram_size=3, heads_per_ngram=2, vocab_size=40, ngram_vocab_size_base=31,
                            make_ngram_vocab_size_divisible_by=8, seed=1234, eos_token_id=EOS)
gr = m.Qwen4MoeTextGatedResidual(cfg)
mix = m.Qwen4MoeTextGatedResidual(cfg, use_combine=False)
ple = m.Qwen4MoeTextPLELayer(cfg, layer_idx=1, ple_layer_index=0)
with torch.no_grad():
    for mod in (gr, mix, ple):
        for name, p in mod.named_parameters():
            p.normal_(0.0, 0.3 if "norm" in name else 0.6)
flat = lambda t: [float(v) for v in t.detach().reshape(-1).tolist()]
T = 16
toks = [3, 39, 0, 12, 12, EOS, 5, 30, 2, 2, 17, EOS, EOS, 8, 1, 33]
x_gr = torch.randn(T, 32) * 1.5
x_ple = torch.randn(T, 32)
seen = {}
ple.ple_embedding.register_forward_hook(lambda mod, a, o: seen.__setitem__("emb", o))
with torch.no_grad():
    mixed, hyper, inj = gr(x_gr)
    assert torch.equal(hyper, x_gr)
    mixed2 = mix(x_gr)
    out = ple(x_ple.unsqueeze(0), torch.tensor([toks]), None)[0]
emb = ple.ple_embedding
src = inspect.getsource(m).encode()
res = {
    "source": "transformers 4906c77ca06737ecc56649c731cf105848224877 Qwen4MoeTextGatedResidual, Qwen4MoeTextPLELayer",
    "modeling_sha256": hashlib.sha256(src).hexdigest(),
    "config": vars(cfg),
    "gr": {"norm": flat(gr.hc_norm.weight), "down": flat(gr.input_mix_weight_down.weight), "up": flat(gr.input_mix_weight_up.weight),
           "inject": flat(gr.block_inject_weight.weight), "x": flat(x_gr), "mixed": flat(mixed), "inject_w": flat(inj)},
    "mixer": {"norm": flat(mix.hc_norm.weight), "down": flat(mix.input_mix_weight_down.weight), "up": flat(mix.input_mix_weight_up.weight),
              "x": flat(x_gr), "mixed": flat(mixed2)},
    "ple": {"multipliers": emb.layer_multipliers.tolist(), "head_sizes": emb.ngram_heads_vocab_sizes.tolist(),
            "head_offsets": emb.ngram_heads_offsets.tolist(), "rows": emb.ngram_embedding.weight.shape[0],
            "table": flat(emb.ngram_embedding.weight), "key_proj": flat(ple.key_proj.weight), "value_proj": flat(ple.value_proj.weight),
            "norm_key": flat(ple.norm_key.weight), "norm_query": flat(ple.norm_query.weight), "norm_conv": flat(ple.norm_conv.weight),
            "conv": flat(ple.conv1d.weight), "kernel": ple.conv1d.kernel_size[0], "dilation": ple.conv1d.dilation[0],
            "tokens": toks, "x": flat(x_ple), "emb": flat(seen["emb"][0]), "out": flat(out)},
}
json.dump(res, open(out_path, "w"), separators=(",", ":"))
print(json.dumps({"modeling_sha256": res["modeling_sha256"], "rows": res["ple"]["rows"], "kernel": res["ple"]["kernel"],
                  "dilation": res["ple"]["dilation"], "bytes": len(json.dumps(res, separators=(",", ":")))}))

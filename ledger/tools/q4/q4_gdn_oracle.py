"""Q4-06 fixture: transformers Qwen4MoeTextGatedDeltaNet on a tiny configuration with seeded random weights, float32,
no cache (zero conv history and state; the chunked delta-rule path for the whole sequence).

Release structure kept: value heads = 2 x key heads (each key head serves two consecutive value heads), conv kernel 4,
output gate sigmoid (output_gate_type), gated-norm weight used as is (not 1 + w). Widths are small.
usage: python -I q4_gdn_oracle.py OUT.json
"""
import hashlib, inspect, json, sys, types
import torch
from transformers.models.qwen4_moe import modeling_qwen4_moe as m

out_path = sys.argv[1]
torch.manual_seed(20261205)
cfg = types.SimpleNamespace(hidden_size=16, linear_num_value_heads=4, linear_num_key_heads=2, linear_key_head_dim=8,
                            linear_value_head_dim=6, linear_conv_kernel_dim=4, hidden_act="silu", rms_norm_eps=1e-6,
                            output_gate_type="sigmoid", layer_types=["linear_attention"])
g = m.Qwen4MoeTextGatedDeltaNet(cfg, 0)
with torch.no_grad():
    for name, p in g.named_parameters():
        if name == "A_log":
            p.copy_(torch.log(torch.empty_like(p).uniform_(0.05, 4.0)))
        elif name == "dt_bias":
            p.normal_(0.0, 1.0)
        elif name == "norm.weight":
            p.normal_(1.0, 0.3)
        else:
            p.normal_(0.0, 0.4)
flat = lambda t: [float(v) for v in t.detach().reshape(-1).tolist()]
T = 20
x = torch.randn(1, T, 16)
with torch.no_grad():
    out = g(x)[0]
    # The token-by-token rule on the same inputs, as a check of the fixture itself.
    qkv = torch.nn.functional.silu(torch.nn.functional.conv1d(g.in_proj_qkv(x).transpose(1, 2), g.conv1d.weight, padding=3, groups=g.conv_dim)[..., :T]).transpose(1, 2)
    q, k, v = torch.split(qkv, [g.key_dim, g.key_dim, g.value_dim], dim=-1)
    beta = g.in_proj_b(x).sigmoid()
    gg = -g.A_log.float().exp() * torch.nn.functional.softplus(g.in_proj_a(x).float() + g.dt_bias)
    core, _ = m.torch_recurrent_gated_delta_rule(q.reshape(1, T, 2, 8), k.reshape(1, T, 2, 8), v.reshape(1, T, 4, 6), g=gg, beta=beta,
                                                use_qk_l2norm_in_kernel=True)
    core = g.norm(core.reshape(-1, 6), g.in_proj_z(x).reshape(-1, 6)).reshape(1, T, -1)
    recur = g.out_proj(core)[0]
src = inspect.getsource(m).encode()
res = {
    "source": "transformers 4906c77ca06737ecc56649c731cf105848224877 Qwen4MoeTextGatedDeltaNet",
    "modeling_sha256": hashlib.sha256(src).hexdigest(),
    "config": {k2: v2 for k2, v2 in vars(cfg).items() if k2 != "layer_types"},
    "in_qkv": flat(g.in_proj_qkv.weight), "in_z": flat(g.in_proj_z.weight), "in_b": flat(g.in_proj_b.weight),
    "in_a": flat(g.in_proj_a.weight), "conv": flat(g.conv1d.weight), "dt_bias": flat(g.dt_bias), "a_log": flat(g.A_log),
    "norm": flat(g.norm.weight), "out_proj": flat(g.out_proj.weight), "x": flat(x[0]), "out": flat(out),
    "chunk_vs_recurrent_max_abs": float((out - recur).abs().max()),
}
json.dump(res, open(out_path, "w"), separators=(",", ":"))
print(json.dumps({"modeling_sha256": res["modeling_sha256"], "chunk_vs_recurrent_max_abs": res["chunk_vs_recurrent_max_abs"],
                  "out_abs_max": float(out.abs().max()), "bytes": len(json.dumps(res, separators=(",", ":")))}))

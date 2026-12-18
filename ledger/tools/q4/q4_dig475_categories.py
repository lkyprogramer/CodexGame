#!/usr/bin/env python3
"""v3.0.475: per-category kernel time per decode step for our engine and NInfer, from two q4_dig475_ktrace_agg.py JSONs.

Usage: python3 -IB q4_dig475_categories.py <ours.json> <ninfer.json> [out.json]
Categories (regular expressions on the demangled name and grid): hc = HC down/inject GEMV, mix, inject and norms;
dense = GDN / QSA / PLE projections, shared expert; experts = routed experts with their activation and combine;
gdn core / qsa core = the non-GEMV kernels of the two mixers; head = LM head and greedy pick / sampling."""
import json, re, sys
OURS = [("readahead", r"read_ahead"), ("experts(routed)", r"gemv_iq|swiglu_q8|moe_combine|rep_rows"), ("router", r"router"),
        ("hc", r"hc_mix|hc_inject|rms_groups|gemv_bf16 @3[23]x"), ("head", r"gemv_nvfp4|gemv_q8_0 @8197|head_scatter"),
        ("dense+shared", r"gemv_q6|gemv_bf16|q4_swiglu"), ("gdn core", r"gdn|conv_|gated_norm"), ("qsa core", r"attn|idx_|mul_sigmoid")]
NINF = [("readahead", r"read_ahead"), ("experts(routed)", r"moe_decode_(up|down_rows)_kernel<\(ggml_type\)(16|17|18|21|22|23|29)|moe_decode_prep"),
        ("dense+shared", r"moe_decode_(up|down)_kernel<\(ggml_type\)8"), ("router", r"route"), ("hc", r"hc_|decode_store"),
        ("head", r"ggml_type\)14.*@896x|sampling|embed"), ("dense+shared", r"gguf|quantize_vector|bf16_general_gemv"),
        ("gdn core", r"gated_delta|causal_conv|rmsnorm_warp"), ("qsa core", r"sparse_attention|qsa|kv_cache_append|rmsnorm_rope|sigmoid_gate")]
def agg(path, rules):
    d = json.load(open(path)); m = {}
    for k in d["kernels"]:
        c = next((c for c, r in rules if re.search(r, k["name"])), "misc")
        s = m.setdefault(c, {"us": 0.0, "wall": 0.0}); s["us"] += k["us"]; s["wall"] += k["wall"]
    return d, m
do, mo = agg(sys.argv[1], OURS); dn, mn = agg(sys.argv[2], NINF)
rows = []
for c in ["hc", "dense+shared", "gdn core", "experts(routed)", "qsa core", "router", "head", "misc", "readahead"]:
    o, n = mo.get(c, {"us": 0, "wall": 0}), mn.get(c, {"us": 0, "wall": 0})
    rows.append({"category": c, "ours_wall_us": round(o["wall"], 1), "ninfer_wall_us": round(n["wall"], 1), "diff_wall_us": round(o["wall"] - n["wall"], 1),
                 "ours_sum_us": round(o["us"], 1), "ninfer_sum_us": round(n["us"], 1)})
tot = {"ours": {"span_us": round(do["span_us"], 1), "busy_us": round(do["busy_us"], 1), "ra_only_us": round(do["ra_only_us"], 1), "idle_us": round(do["idle_us"], 1)},
       "ninfer": {"span_us": round(dn["span_us"], 1), "busy_us": round(dn["busy_us"], 1), "ra_only_us": round(dn["ra_only_us"], 1), "idle_us": round(dn["idle_us"], 1)}}
for r in rows: print("%-16s ours %7.1f  ninfer %7.1f  diff %+7.1f   (sums %7.1f / %7.1f)" % (r["category"], r["ours_wall_us"], r["ninfer_wall_us"], r["diff_wall_us"], r["ours_sum_us"], r["ninfer_sum_us"]))
print(json.dumps(tot))
if len(sys.argv) > 3: json.dump({"rows": rows, "totals": tot}, open(sys.argv[3], "w"), indent=1)

#!/usr/bin/env python3
"""v3.0.477: per-category in-graph time of one launch per width, from the q4_dig475_ktrace_agg.py JSONs of a q4_verify477.sh run.

Usage: python3 -IB q4_verify477_categories.py <dir with kernels_<phase>.json> [experts.txt] [out.json]
Categories (regular expressions on name and grid): hc = HC down GEMV (BF16, plain or MMA), mix, inject and norms; dense = GDN / QSA /
PLE projections and the shared expert; experts = routed experts with activation and combine; gdn / qsa core = the mixers' non-GEMV
kernels; head = LM head and greedy pick. With experts.txt (q4_verify477b.sh) the routed-expert bytes per launch follow from the
distinct experts per visit at 0.410 GB per 320 expert visits (v3.0.470 census), and their rate in GB/ms."""
import json, re, sys
d = sys.argv[1]
RULES = [("readahead", r"read_ahead"), ("experts", r"gemv_iq|swiglu_q8|moe_combine|rep_rows"), ("router", r"router"),
         ("hc", r"hc_mix|hc_inject|rms_groups|gemv_bf16 @3[23]x|gemv_bf16_mma @1[67]x"), ("head", r"gemv_nvfp4|gemv_q8_0|head_scatter"),
         ("gdn core", r"gdn|conv_silu|conv_state|gated_norm"), ("qsa core", r"attn|idx_|mul_sigmoid|fp8_rows"),
         ("dense+shared", r"gemv_q6|gemv_bf16|q4_swiglu"), ("ple/misc", r".")]
W = ["decode", "verify_1", "verify_2", "verify_4", "verify_8"]
C = ["hc", "dense+shared", "experts", "qsa core", "gdn core", "head", "router", "ple/misc"]
tab, tot = {}, {}
for w in W:
    j = json.load(open("%s/kernels_%s.json" % (d, w)))
    t = dict.fromkeys(C, 0.0)
    for k in j["kernels"]:
        c = next(c for c, r in RULES if re.search(r, k["name"]))
        if c != "readahead": t[c] += k["wall"]
    tab[w] = t; tot[w] = {"busy_us": j["busy_us"], "ra_only_us": j["ra_only_us"], "replays": j["replays"]}
print("%-13s" % "us/launch" + "".join("%11s" % w for w in W))
for c in C: print("%-13s" % c + "".join("%11.1f" % tab[w][c] for w in W))
print("%-13s" % "ra only" + "".join("%11.1f" % tot[w]["ra_only_us"] for w in W))
print("%-13s" % "busy" + "".join("%11.1f" % tot[w]["busy_us"] for w in W))
fixed = ["hc", "dense+shared", "gdn core", "head", "router", "ple/misc"]
print("%-13s" % "fixed-byte" + "".join("%11.1f" % sum(tab[w][c] for c in fixed) for w in W), "(weights read once whatever the width)")
ex = {}
if len(sys.argv) > 2:
    for line in open(sys.argv[2]):
        m = re.match(r"(verify_\d+) distinct experts summed over (\d+) visits: (\d+)", line)
        if m: ex[m.group(1)] = int(m.group(3))
    for w in W[1:]:
        if w in ex:
            gb = 0.410 * ex[w] / 320
            print("experts %s: %d expert visits, %.3f GB, %.1f us -> %.3f GB/ms" % (w, ex[w], gb, tab[w]["experts"], gb / tab[w]["experts"] * 1e3))
if len(sys.argv) > 3: json.dump({"us_per_launch": tab, "totals": tot, "expert_visits": ex}, open(sys.argv[3], "w"), indent=1)

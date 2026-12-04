"""Q4-08 GPU P0 parity (contract: docs/07_tasks.md, Q4 M1 row, v3.0.182).

Compares qwen4-gpu outputs (dir G) with the qwen4-ref oracle (dir R, same ids):
  G1 layer isolation  teacher-forced layer outputs (input = the oracle's previous layer output);
                      delta_rel = |G_l - R_l| / |R_l - R_(l-1)| over all tokens, l >= 1
                      PASS: max <= 1e-2 and median <= 1e-3, per prompt
  G2 free run logits  PASS: mean |dNLL| <= 0.02, max |dNLL| <= 0.1, and the same top-1 at every
                      position where the oracle's top-1 / top-2 logit gap >= 0.05
  G3 chunk invariance one token per launch against the one-launch trace: max |dlogit| <= 0.05 and
                      the same argmax wherever the trace's top-2 gap >= 0.05
  report only         free-run delta_rel per layer, KL(oracle || gpu) per position, load and run
                      times, weight bytes, peak device memory, the greedy continuation
Usage: python -I q4gpu_cmp.py R G [tokenizer.json]. Writes G/cmp.json; the last line is the verdict.
"""
import array, glob, json, math, os, statistics, sys

R, G = sys.argv[1], sys.argv[2]
TOK = sys.argv[3] if len(sys.argv) > 3 else None
SH = 4 * 2048
G1_MAX, G1_MED, G2_MEAN, G2_MAX, GAP, G3_MAX = 1e-2, 1e-3, 0.02, 0.1, 0.05, 0.05


def f32(path):
    a = array.array("f")
    with open(path, "rb") as f:
        a.frombytes(f.read())
    return a


def sqdist(a, b, o, n):
    return sum((x - y) * (x - y) for x, y in zip(a[o:o + n], b[o:o + n]))


def delta_rel(gpu, ref, layers, per):
    out = [None]
    for l in range(1, layers):
        num = sqdist(gpu, ref, l * per, per)
        den = sum((x - y) * (x - y) for x, y in zip(ref[l * per:(l + 1) * per], ref[(l - 1) * per:l * per]))
        out.append(math.sqrt(num / den) if den > 0 else float("inf"))
    return out


def lse(v):
    m = max(v)
    return m + math.log(sum(math.exp(x - m) for x in v))


def kl(r, g):
    lr, lg = lse(r), lse(g)
    return sum(math.exp(a - lr) * ((a - lr) - (b - lg)) for a, b in zip(r, g))


tok = None
if TOK:
    from tokenizers import Tokenizer
    tok = Tokenizer.from_file(TOK)
out = {"oracle": R, "gpu": G, "thresholds": {"g1_max": G1_MAX, "g1_median": G1_MED, "g2_mean": G2_MEAN, "g2_max": G2_MAX, "gap": GAP, "g3_max": G3_MAX}, "prompts": []}
ok_all = True
for gj in sorted(glob.glob(os.path.join(G, "p[0-9].json"))):
    p = os.path.basename(gj)[:-5]
    g, r = json.load(open(gj)), json.load(open(os.path.join(R, p + ".json")))
    assert g["tokens"] == r["tokens"], p
    n, V = len(g["tokens"]), None
    layers = len(r["layer_rms"])
    per = n * SH
    row = {"prompt": p, "tokens": n}
    # G1
    rl = f32(os.path.join(R, p + ".layers.f32"))
    assert len(rl) == layers * per, (p, len(rl), layers * per)
    tl = f32(os.path.join(G, p + ".teacher.layers.f32"))
    fl = f32(os.path.join(G, p + ".layers.f32"))
    assert len(tl) == len(rl) == len(fl), p
    t_dr, f_dr = delta_rel(tl, rl, layers, per), delta_rel(fl, rl, layers, per)
    l0 = math.sqrt(sqdist(tl, rl, 0, per) / sqdist(rl, array.array("f", bytes(4 * per)), 0, per))
    td = t_dr[1:]
    g1 = max(td) <= G1_MAX and statistics.median(td) <= G1_MED
    row["g1"] = {"pass": g1, "layer0_rel": l0, "delta_rel_max": max(td), "delta_rel_median": statistics.median(td),
                 "worst_layer": 1 + td.index(max(td)), "teacher_delta_rel": [None] + [float("%.3g" % x) for x in td],
                 "free_delta_rel": [None] + [float("%.3g" % x) for x in f_dr[1:]]}
    # G2
    rlog, glog = f32(os.path.join(R, p + ".logits.f32")), f32(os.path.join(G, p + ".logits.f32"))
    V = len(rlog) // n
    assert len(glog) == len(rlog) == n * V, p
    dn, top_bad, kls = [], [], []
    for i in range(n):
        rp, gp = r["positions"][i], g["positions"][i]
        if rp["next_nll"] is not None:
            dn.append(gp["next_nll"] - rp["next_nll"])
        gap = rp["top"][0][1] - rp["top"][1][1]
        if gp["top"][0][0] != rp["top"][0][0] and gap >= GAP:
            top_bad.append(i)
        kls.append(kl(rlog[i * V:(i + 1) * V], glog[i * V:(i + 1) * V]))
    mad = sum(map(abs, dn)) / len(dn)
    g2 = mad <= G2_MEAN and max(map(abs, dn)) <= G2_MAX and not top_bad
    row["g2"] = {"pass": g2, "mean_abs_dnll": mad, "max_abs_dnll": max(map(abs, dn)), "top1_mismatch_beyond_gap": top_bad,
                 "top1_agree": sum(g["positions"][i]["top"][0][0] == r["positions"][i]["top"][0][0] for i in range(n)),
                 "kl_mean": sum(kls) / n, "kl_max": max(kls), "dnll": [float("%.3g" % x) for x in dn]}
    # G3
    sw = g["stepwise"]
    bad3 = [i for i in range(n) if not sw["argmax_agree"][i] and g["positions"][i]["top"][0][1] - g["positions"][i]["top"][1][1] >= GAP]
    g3 = max(sw["max_abs_logit_diff"]) <= G3_MAX and not bad3
    row["g3"] = {"pass": g3, "max_abs_logit_diff": max(sw["max_abs_logit_diff"]), "argmax_mismatch_beyond_gap": bad3}
    # report only
    rep = {k: g.get(k) for k in ("load_seconds", "weight_bytes", "trace_seconds", "capacity", "profile")}
    memf = os.path.join(G, p + ".mem")
    if os.path.exists(memf):
        vals = [int(x) for x in open(memf).read().split() if x.isdigit()]
        rep["peak_device_mib"] = max(vals) if vals else None
    if "generate" in g:
        rep["generate"] = dict(g["generate"])
        if tok:
            rep["generate"]["text"] = tok.decode(g["generate"]["ids"])
    if "teacher" in g:
        tp = g["teacher"]["positions"]
        rep["teacher_top1_agree"] = sum(tp[i]["top"][0][0] == r["positions"][i]["top"][0][0] for i in range(n))
    row["report"] = rep
    row["pass"] = g1 and g2 and g3
    ok_all &= row["pass"]
    out["prompts"].append(row)
    print(p, "G1", g1, "%.3g/%.3g" % (max(td), statistics.median(td)), "G2", g2, "%.4f/%.4f" % (mad, max(map(abs, dn))), "G3", g3,
          "%.3g" % max(sw["max_abs_logit_diff"]), "gen", repr(rep.get("generate", {}).get("text")))
out["verdict"] = "PASS" if ok_all and len(out["prompts"]) == 3 else "FAIL"
json.dump(out, open(os.path.join(G, "cmp.json"), "w"), indent=1)
print("verdict", out["verdict"])

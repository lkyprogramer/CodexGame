"""Q4-08 GPU P0 parity (contract: docs/07_tasks.md, Q4 M1 row, v3.0.182; non-finite gate and raw G3 v3.0.183).

Compares qwen4-gpu outputs (dir G) with the qwen4-ref oracle (dir R, same ids):
  G0 inputs           the GPU and oracle token sequences equal R/<p>.ids exactly; every array read (oracle
                      logits and layers; GPU logits, layers, teacher layers, step logits) and every NLL in the
                      JSON reports is finite (a NaN would be skipped by max(), so it is counted first)
  G1 layer isolation  teacher-forced layer outputs (input = the oracle's previous layer output);
                      delta_rel = |G_l - R_l| / |R_l - R_(l-1)| over all tokens, l >= 1
                      PASS: max <= 1e-2 and median <= 1e-3, per prompt
  G2 free run logits  PASS: mean |dNLL| <= 0.02, max |dNLL| <= 0.1, and the same top-1 at every
                      position where the oracle's top-1 / top-2 logit gap >= 0.05
  G3 chunk invariance one token per launch (G/<p>.stepwise.f32) against the one-launch trace
                      (G/<p>.logits.f32), recomputed here from the raw values: max |dlogit| <= 0.05 and the
                      same argmax wherever the trace's top-2 gap >= 0.05. Without the step file (a binary
                      before v3.0.183) G3 is null (pending), never PASS.
  report only         free-run delta_rel per layer, KL(oracle || gpu) per position, load and run
                      times, weight bytes, peak device memory, the greedy continuation, the binary's own
                      stepwise summary, sha256 of every input file
Usage: python -I q4gpu_cmp.py R G [tokenizer.json]. Writes G/cmp.json; the last line is the verdict
(PASS only when G0-G3 pass for all three prompts; INCOMPLETE when a gate is pending; else FAIL).
"""
import array, glob, hashlib, heapq, json, math, os, statistics, sys

R, G = sys.argv[1], sys.argv[2]
TOK = sys.argv[3] if len(sys.argv) > 3 else None
SH = 4 * 2048
G1_MAX, G1_MED, G2_MEAN, G2_MAX, GAP, G3_MAX = 1e-2, 1e-3, 0.02, 0.1, 0.05, 0.05


def f32(path):
    a = array.array("f")
    with open(path, "rb") as f:
        a.frombytes(f.read())
    return a


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def nonfinite(a):
    return len(a) - sum(map(math.isfinite, a))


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


def argmax(v):
    return max(range(len(v)), key=v.__getitem__)


tok = None
if TOK:
    from tokenizers import Tokenizer
    tok = Tokenizer.from_file(TOK)
out = {"oracle": R, "gpu": G, "thresholds": {"g1_max": G1_MAX, "g1_median": G1_MED, "g2_mean": G2_MEAN, "g2_max": G2_MAX, "gap": GAP, "g3_max": G3_MAX},
       "prompts": [], "inputs_sha256": {}}
ok_all, pending = True, False
for gj in sorted(glob.glob(os.path.join(G, "p[0-9].json"))):
    p = os.path.basename(gj)[:-5]
    g, r = json.load(open(gj)), json.load(open(os.path.join(R, p + ".json")))
    ids = [int(x) for x in open(os.path.join(R, p + ".ids")).read().split()]
    n, V = len(g["tokens"]), None
    layers = len(r["layer_rms"])
    per = n * SH
    row = {"prompt": p, "tokens": n}
    files = {k: os.path.join(d, p + suf) for k, d, suf in (("oracle_json", R, ".json"), ("oracle_ids", R, ".ids"), ("oracle_layers", R, ".layers.f32"),
                                                          ("oracle_logits", R, ".logits.f32"), ("gpu_json", G, ".json"), ("gpu_layers", G, ".layers.f32"),
                                                          ("gpu_teacher_layers", G, ".teacher.layers.f32"), ("gpu_logits", G, ".logits.f32"),
                                                          ("gpu_stepwise", G, ".stepwise.f32"))}
    out["inputs_sha256"][p] = {k: sha(f) for k, f in files.items() if os.path.exists(f)}
    # G0: exact tokens, finite values
    rl, tl, fl = f32(files["oracle_layers"]), f32(files["gpu_teacher_layers"]), f32(files["gpu_layers"])
    rlog, glog = f32(files["oracle_logits"]), f32(files["gpu_logits"])
    step = f32(files["gpu_stepwise"]) if os.path.exists(files["gpu_stepwise"]) else None
    arrays = {"oracle_layers": rl, "gpu_teacher_layers": tl, "gpu_layers": fl, "oracle_logits": rlog, "gpu_logits": glog}
    if step is not None:
        arrays["gpu_stepwise"] = step
    nf = {k: nonfinite(a) for k, a in arrays.items()}
    nll_vals = [x["next_nll"] for x in r["positions"][:-1]] + [x["next_nll"] for x in g["positions"][:-1]]
    nf["json_nll"] = sum(1 for x in nll_vals if x is None or not math.isfinite(x))
    sizes_ok = len(rl) == len(tl) == len(fl) == layers * per and len(rlog) == len(glog) and len(rlog) % n == 0 and (step is None or len(step) == len(glog))
    g0 = g["tokens"] == r["tokens"] == ids and sizes_ok and not any(nf.values())
    row["g0"] = {"pass": g0, "tokens_equal": g["tokens"] == r["tokens"] == ids, "sizes_ok": sizes_ok, "nonfinite": nf}
    if not g0:
        row.update({"g1": None, "g2": None, "g3": None, "pass": False})
        ok_all = False
        out["prompts"].append(row)
        print(p, "G0 False", row["g0"])
        continue
    V = len(rlog) // n
    # G1
    t_dr, f_dr = delta_rel(tl, rl, layers, per), delta_rel(fl, rl, layers, per)
    l0 = math.sqrt(sqdist(tl, rl, 0, per) / sqdist(rl, array.array("f", bytes(4 * per)), 0, per))
    td = t_dr[1:]
    g1 = max(td) <= G1_MAX and statistics.median(td) <= G1_MED
    row["g1"] = {"pass": g1, "layer0_rel": l0, "delta_rel_max": max(td), "delta_rel_median": statistics.median(td),
                 "worst_layer": 1 + td.index(max(td)), "teacher_delta_rel": [None] + [float("%.3g" % x) for x in td],
                 "free_delta_rel": [None] + [float("%.3g" % x) for x in f_dr[1:]]}
    # G2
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
    # G3 from the raw step logits
    sw = g.get("stepwise", {})
    if step is None:
        row["g3"] = {"pass": None, "why": "no %s.stepwise.f32: the binary kept only a summary (max, argmax flag); pending" % p,
                     "binary_summary_max": max(sw.get("max_abs_logit_diff", [float("nan")]))}
        g3 = None
    else:
        mx, bad3 = [], []
        for i in range(n):
            s, f = step[i * V:(i + 1) * V], glog[i * V:(i + 1) * V]
            mx.append(max(abs(a - b) for a, b in zip(s, f)))
            t2 = heapq.nlargest(2, f)
            if argmax(s) != argmax(f) and t2[0] - t2[1] >= GAP:
                bad3.append(i)
        g3 = max(mx) <= G3_MAX and not bad3
        row["g3"] = {"pass": g3, "max_abs_logit_diff": max(mx), "per_position": [float("%.3g" % x) for x in mx], "argmax_mismatch_beyond_gap": bad3,
                     "binary_summary_max": max(sw["max_abs_logit_diff"]) if sw.get("max_abs_logit_diff") else None}
    # report only
    rep = {k: g.get(k) for k in ("load_seconds", "weight_bytes", "trace_seconds", "capacity", "profile", "nonfinite")}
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
    row["pass"] = bool(g0 and g1 and g2 and g3)
    pending |= g3 is None
    ok_all &= row["pass"]
    out["prompts"].append(row)
    print(p, "G0", g0, "G1", g1, "%.3g/%.3g" % (max(td), statistics.median(td)), "G2", g2, "%.4f/%.4f" % (mad, max(map(abs, dn))), "G3", g3,
          "%.3g" % row["g3"]["max_abs_logit_diff"] if g3 is not None else "pending", "gen", repr(rep.get("generate", {}).get("text")))
complete = len(out["prompts"]) == 3
out["verdict"] = "PASS" if ok_all and complete else ("INCOMPLETE" if pending and complete and all(x["g0"]["pass"] and x["g1"]["pass"] and x["g2"]["pass"] and x["g3"]["pass"] is not False for x in out["prompts"]) else "FAIL")
json.dump(out, open(os.path.join(G, "cmp.json"), "w"), indent=1)
print("verdict", out["verdict"])

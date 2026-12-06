#!/usr/bin/env python3
"""LQ-R00 math reference on real weights (queue 2026-12-06b, v3.0.199): strict check of the receipts, prompt by prompt.

Per Q4-08 prompt (p1, p2, p3; ids of the refd run) six CPU runs of one binary:
  r  qwen4-ref (the trunk)            t1 qwen4-loop-ref --passes 1      a2 --passes 2 --anchor-only
  t2 --passes 2                       t3 --passes 3                     n3 --passes 3 --s-hat mul_ref_rms
Gates, recomputed from the files on disk:
  receipts  each loop run names its arm (passes, ablation, s_hat), core 12..28, mixers [15, 19, 23, 27], 202 zero LoRA B,
            visits in prelude / core x T / coda order; every run has the refd ids as tokens and no non-finite value;
            logits are [tokens][vocab] f32, layers [visits][tokens][WIDTH] f32;
  R1        t1 == r byte for byte (logits and every layer): the looped driver at T = 1 is the trunk;
  R2        a2 logits == t1 logits; a2's pass-1 visits == its pass-0 visits; a2's coda == t1's coda;
  R3        t2, t3 and n3 keep t1's visits 0..core_end-1 byte for byte (prelude and pass 0); t2, t3 differ from t1 and
            from each other;
  N         n3 differs from t3 (the s_hat construction matters);
  runs      rcs == "0" and 18 run lines with rc=0 in STATUS.
Report only: r vs the refd files of the older binary (byte equality); per prompt and arm (t2, t3, n3) against t1 the
Q4-08 quantities (coda delta_rel per layer, |dNLL| of the next token, KL(t1 || arm), top-1 agreement) and their ratio to
the P0 GPU error of Q4-08 (cmp.json, same prompts).
usage: lq_r00_ref_check.py QUEUE_DIR --ref REFD --p0 CMP_JSON --rcs N [--out FILE]; prints the json, then PASS or FAIL.
"""
import array, hashlib, json, math, os, re, statistics, sys

PROMPTS = ("p1", "p2", "p3")
CORE = (12, 28)
LAYERS = 40
MIXERS = [15, 19, 23, 27]
ZERO_LORA_B = 202
WIDTH = 4 * 2048
ARMS = {"t1": (1, "None", "rms_match"), "a2": (2, "AnchorOnly", "rms_match"), "t2": (2, "None", "rms_match"),
        "t3": (3, "None", "rms_match"), "n3": (3, "None", "mul_ref_rms")}
RUNS = ("r",) + tuple(ARMS)


def jload(path):
    with open(path) as f:
        return json.load(f)


def raw(path):
    with open(path, "rb") as f:
        return f.read()


def f32(b):
    a = array.array("f")
    a.frombytes(b)
    return a


def sha(b):
    return hashlib.sha256(b).hexdigest()


def order(t):
    return list(range(CORE[1])) + [l for _ in range(1, t) for l in range(*CORE)] + list(range(CORE[1], LAYERS))


def lse(v):
    m = max(v)
    return m + math.log(sum(math.exp(x - m) for x in v))


def kl(r, g):
    lr, lg = lse(r), lse(g)
    return sum(math.exp(a - lr) * ((a - lr) - (b - lg)) for a, b in zip(r, g))


def sqd(a, b):
    return sum((x - y) * (x - y) for x, y in zip(a, b))


def visit(b, i, n):
    """Visit i of a layers file, as bytes."""
    w = 4 * n * WIDTH
    return b[i * w:(i + 1) * w]


def compare(base, arm, bl, al, n, coda_at):
    """Q4-08 G1 / G2 quantities of an arm against t1. coda_at: the arm's visit index of layer CORE[1]."""
    V = len(base["logits"]) // n
    dn, kls, top = [], [], 0
    for i in range(n):
        rp, ap = base["json"]["positions"][i], arm["json"]["positions"][i]
        if rp["next_nll"] is not None:
            dn.append(ap["next_nll"] - rp["next_nll"])
        top += ap["top"][0][0] == rp["top"][0][0]
        kls.append(kl(base["logits"][i * V:(i + 1) * V], arm["logits"][i * V:(i + 1) * V]))
    rel = []
    for j in range(LAYERS - CORE[1]):
        b1, b0, a1 = f32(visit(bl, CORE[1] + j, n)), f32(visit(bl, CORE[1] + j - 1, n)), f32(visit(al, coda_at + j, n))
        den = sqd(b1, b0)
        rel.append(math.sqrt(sqd(a1, b1) / den) if den > 0 else float("inf"))
    return {"mean_abs_dnll": sum(map(abs, dn)) / len(dn), "max_abs_dnll": max(map(abs, dn)), "kl_mean": sum(kls) / n, "kl_max": max(kls),
            "top1_agree": top, "positions": n, "coda_delta_rel": [float("%.4g" % x) for x in rel], "coda_delta_rel_min": min(rel),
            "coda_delta_rel_median": statistics.median(rel)}


def check_prompt(q, p, ref):
    errs, info = [], {}
    try:
        with open(os.path.join(ref, p + ".ids")) as f:
            ids = [int(x) for x in f.read().split()]
        runs = {a: {"json": jload(os.path.join(q, "%s_%s.json" % (p, a))), "lb": raw(os.path.join(q, "%s_%s.logits.f32" % (p, a))),
                    "yb": raw(os.path.join(q, "%s_%s.layers.f32" % (p, a)))} for a in RUNS}
    except (OSError, ValueError) as e:
        return ["receipts: %r" % e], info, None
    n = len(ids)
    for a, r in runs.items():
        j = r["json"]
        if j.get("tokens") != ids:
            errs.append("%s: tokens differ from the refd ids" % a)
        nf = j.get("nonfinite") or {}
        if nf.get("logits") != 0 or nf.get("layers") != 0:
            errs.append("%s: non-finite %r" % (a, nf))
        visits = LAYERS if a == "r" else len(order(ARMS[a][0]))
        if len(r["lb"]) % (4 * n) or len(r["yb"]) != 4 * visits * n * WIDTH or len(j.get("layer_rms") or []) != visits:
            errs.append("%s: %d logits bytes, %d layer bytes, %d RMS rows for %d visits" % (a, len(r["lb"]), len(r["yb"]), len(j.get("layer_rms") or []), visits))
        if a == "r":
            continue
        t, ab, sh = ARMS[a]
        want = {"passes": t, "ablation": ab, "s_hat_mode": sh, "core": list(CORE), "mixer_layers": MIXERS, "zero_lora_b": ZERO_LORA_B, "visit_layers": order(t)}
        bad = [k for k, v in want.items() if j.get(k) != v]
        if bad:
            errs.append("%s: receipt fields %s" % (a, bad))
    if errs:
        return errs, info, None
    lb = {a: r["lb"] for a, r in runs.items()}
    yb = {a: r["yb"] for a, r in runs.items()}
    info["sha256"] = {a: {"logits": sha(lb[a]), "layers": sha(yb[a])} for a in RUNS}
    if lb["t1"] != lb["r"] or yb["t1"] != yb["r"]:
        errs.append("R1: t1 differs from the trunk run r")
    if lb["a2"] != lb["t1"]:
        errs.append("R2: anchor-only T2 logits differ from T1")
    k = CORE[1] - CORE[0]
    if any(visit(yb["a2"], CORE[0] + i, n) != visit(yb["a2"], CORE[1] + i, n) for i in range(k)):
        errs.append("R2: anchor-only pass 1 does not repeat pass 0")
    if any(visit(yb["a2"], CORE[1] + k + j, n) != visit(yb["t1"], CORE[1] + j, n) for j in range(LAYERS - CORE[1])):
        errs.append("R2: anchor-only coda differs from T1's")
    for a in ("t2", "t3", "n3"):
        if any(visit(yb[a], i, n) != visit(yb["t1"], i, n) for i in range(CORE[1])):
            errs.append("R3: %s changes a visit before the second pass" % a)
    if lb["t2"] == lb["t1"] or lb["t3"] == lb["t1"] or lb["t3"] == lb["t2"]:
        errs.append("R3: a further pass leaves the logits unchanged")
    if lb["n3"] == lb["t3"]:
        errs.append("N: mul_ref_rms gives the same logits as rms_match")
    try:
        info["r_equals_refd"] = {"logits": lb["r"] == raw(os.path.join(ref, p + ".logits.f32")), "layers": yb["r"] == raw(os.path.join(ref, p + ".layers.f32"))}
    except OSError as e:
        info["r_equals_refd"] = repr(e)
    base = {"json": runs["t1"]["json"], "logits": f32(lb["t1"])}
    cmp = {}
    for a in ("t2", "t3", "n3"):
        coda_at = len(order(ARMS[a][0])) - (LAYERS - CORE[1])
        cmp[a] = compare(base, {"json": runs[a]["json"], "logits": f32(lb[a])}, yb["t1"], yb[a], n, coda_at)
    return errs, info, cmp


def check(q, ref, p0, rcs):
    res = {"prompts": {}, "notes": []}
    ok = rcs == "0"
    p0j = {}
    try:
        p0j = {r["prompt"]: r for r in jload(p0)["prompts"]}
    except (OSError, ValueError, KeyError, TypeError) as e:
        res["notes"].append("P0 cmp.json: %r (report only)" % e)
    for p in PROMPTS:
        errs, info, cmp = check_prompt(q, p, ref)
        row = {"errors": errs, **info}
        if cmp:
            g1, g2 = (p0j.get(p) or {}).get("g1") or {}, (p0j.get(p) or {}).get("g2") or {}
            td = (g1.get("teacher_delta_rel") or [])[CORE[1]:LAYERS]
            for a, c in cmp.items():
                if g2.get("kl_mean") and g2.get("mean_abs_dnll") and len(td) == LAYERS - CORE[1] and all(td):
                    c["vs_p0"] = {"kl_mean": c["kl_mean"] / g2["kl_mean"], "mean_abs_dnll": c["mean_abs_dnll"] / g2["mean_abs_dnll"],
                                  "coda_delta_rel_min_ratio": min(x / y for x, y in zip(c["coda_delta_rel"], td))}
            row["vs_t1"] = cmp
            row["p0"] = {"kl_mean": g2.get("kl_mean"), "mean_abs_dnll": g2.get("mean_abs_dnll"), "coda_teacher_delta_rel": td}
        res["prompts"][p] = row
        ok &= not errs
    try:
        with open(os.path.join(q, "STATUS")) as f:
            st = f.read()
    except OSError:
        st = ""
    lines = re.findall(r" (p[123]) (%s) rc=(\d+)" % "|".join(RUNS), st)
    want = sorted((p, a) for p in PROMPTS for a in RUNS)
    runs_ok = sorted((p, a) for p, a, _ in lines) == want and all(c == "0" for _, _, c in lines)
    res["runs"] = {"rcs": rcs, "lines": len(lines), "nonzero": ["%s %s" % (p, a) for p, a, c in lines if c != "0"], "ok": runs_ok}
    ok &= runs_ok
    res["verdict"] = "PASS" if ok else "FAIL"
    return res


def main():
    args = sys.argv[1:]
    opt = {}
    for k in ("--ref", "--p0", "--rcs", "--out"):
        if k in args:
            i = args.index(k)
            opt[k] = args[i + 1]
            del args[i:i + 2]
    res = check(args[0], opt["--ref"], opt.get("--p0", ""), opt.get("--rcs", ""))
    text = json.dumps(res, indent=1, sort_keys=True)
    out = opt.get("--out")
    if out:  # the receipt is on disk (tmp, fsync, rename) before the verdict is printed
        tmp = out + ".tmp"
        with open(tmp, "w") as f:
            f.write(text + "\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, out)
    print(text)
    print(res["verdict"])
    return 0 if res["verdict"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""LQ-R02b routing evidence for the fixed-T loop's free-run jumps, P0 (contract: docs/07_tasks.md, LQ row, R02b,
v3.0.216): strict check. R01's S5 (v3.0.207) took the first free-run jump for a near-tie MoE routing flip when the
teacher-forced run was close there; R02b replaces that inference with the routers' logits, GPU and CPU, at every
visit and token, and judges S5 again from them (S5b). R01's S0-S4 and R02's N verdicts carry over through sha256.

One binary F (qwen4-gpu --router, qwen4-loop-ref --router). Inputs, all read from disk:
  Q      the queue dir; O, Q00, RD as for lq_r01_check (R00's T2 / T3 oracle and r00.json, R00's CPU T1 NLLs, refd)
  R01    R01's recheck receipt (r01_recheck.json);  R02: R02's receipt (q02.json)
Runs, on Q4-08 p1..p3 (capacity 8192, one launch):
  B_<p>_t1, B_<p>_t2, B_<p>_t3  GPU, as R01's S_<p>_<a> (--teacher, --generate 32); t2 / t3 with --router
  C_<p>_t2, C_<p>_t3            CPU, qwen4-loop-ref --passes T --router
  N_<f>_<p>_t<T>                GPU, as R02's N run (--loop-fault f), with --router
Parts:
  R0 receipts  B: every file has the sha256 R01's receipt gives for S_<p>_<a> (the files R01 judged); C: logits and
               layers have r00.json's sha256 (the oracle's bytes), tokens = the refd ids; RD's T1 logits are
               r00.json's; N: every file has R02's sha256 for it and the receipt names the fault; router receipts
               {visits 56 / 72, experts 256, top_k 8}; router file sizes; nothing non-finite in a router file
  S5b          per prompt and arm (t2, t3) of a run against C. A row's set: its top_k experts (higher logit first,
               the lower expert on ties, as astral_q4_router). D: the (token, visit) where the free run's set is not
               the CPU's; t*: D's first token and v* its first visit there (no D: t* = n tokens)
    a teacher  same input (teacher-forced): max |router_G - router_C| <= ROUTE (3e-3) at every visit and token
    b window   free run: max |router_G - router_C| <= ROUTE at every token before t* and at (t*, v <= v*); at
               (t*, v*) every swapped pair (x the GPU's, y the CPU's) a near tie on both sides: c_y - c_x and
               g_x - g_y <= NEAR (2 ROUTE)
    c cone     each free-run jump (R01's: delta_rel > 1e-2 against the visit's update) at (t, v) has a set
               difference (t', v') of D in its causal past: t' <= t and v' <= v; all positions
    d effect   at least 4 positions before t* (R01's MIN_CLEAN) and R01's loop effect over them (logits, NLLs) <= 0.1
  P            B_<p>_t2 / t3 pass S5b
  N            negative controls: each N run fails S5b with an unexplained deviation (a, b or c), not only d
  runs         rcs == "0"; one rc=0 line per run in STATUS
Report only: the first set difference (experts, CPU and GPU margins, router error there, the teacher's set), the
counts of set differences and jumps, the teacher's set differences, the effect over every position, router error
quantiles, sha256 of every file read.
usage: lq_r02b_check.py Q --oracle O --r00q Q00 --ref RD --r01 R01_JSON --r02 R02_JSON --rcs N [--out FILE];
prints the json, then PASS or FAIL.
"""
import array, hashlib, json, math, os, re, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lq_r01_check as r01  # noqa: E402

ROUTE = 3e-3
NEAR = 2 * ROUTE
UNEXPLAINED = ("S5b a", "S5b b", "S5b c")
EXPERTS, TOP_K = 256, 8
VISITS = {2: 56, 3: 72}
FAULTS = ("rem", "unfolded", "norm", "nomix", "shared")
B_ARMS = ("t1", "t2", "t3")
CFG = {"width": r01.CFG["width"], "experts": EXPERTS, "top_k": TOP_K, "min_clean": r01.MIN_CLEAN}


def f64(b):
    a = array.array("d")
    a.frombytes(b)
    if sys.byteorder != "little":
        a.byteswap()
    return a


def top(row, k):
    """The row's top k experts as astral_q4_router picks them (higher first, the lower expert on ties), and the order."""
    idx = sorted(range(len(row)), key=lambda e: (-row[e], e))
    return frozenset(idx[:k]), idx


def quant(v, q):
    s = sorted(v)
    return s[min(len(s) - 1, int(q * len(s)))] if s else None


def s5b(n, nv, w, e, k, free, teach, cpu, gr, tr, cr, eff, min_clean, layers=None):
    """S5b for one run: free / teach / cpu are layer outputs [nv][n][w], gr / tr / cr router logits [nv][n][e] (free,
    teacher-forced, CPU); eff(m) gives R01's loop effect (logits_rel, nll_rel) over the first m positions.
    Returns (errors, info); an error starts with its sub-gate (S5b a / b / c / d)."""
    errs = []

    def row(a, v, t):
        o = (v * n + t) * e
        return a[o:o + e]

    ef = [[0.0] * n for _ in range(nv)]
    diff, tdiff, et_max, et_at = [], [], 0.0, None
    for v in range(nv):
        for t in range(n):
            c, g, h = row(cr, v, t), row(gr, v, t), row(tr, v, t)
            sc, ic = top(c, k)
            sg, _ = top(g, k)
            sh, _ = top(h, k)
            ef[v][t] = max(abs(x - y) for x, y in zip(g, c))
            et = max(abs(x - y) for x, y in zip(h, c))
            if et_at is None or et > et_max:
                et_max, et_at = et, (v, t)
            if sg != sc:
                diff.append((t, v))
            if sh != sc:
                tdiff.append({"token": t, "visit": v, "cpu_cut_gap": c[ic[k - 1]] - c[ic[k]], "router_err": et})
    diff.sort()
    ts, vs = diff[0] if diff else (n, None)
    # a: the same input
    if not et_max <= ROUTE:
        errs.append("S5b a: the teacher-forced router is off the CPU's by %.3g at visit %d token %d" % (et_max, et_at[0], et_at[1]))
    # b: the free run up to the first set difference
    win = [(ef[v][t], v, t) for v in range(nv) for t in range(n) if t < ts or (t == ts and v <= vs)]
    wmax = max(win) if win else (0.0, None, None)
    if not wmax[0] <= ROUTE:
        errs.append("S5b b: the free run's router is off the CPU's by %.3g at visit %d token %d, before the first set difference" % wmax)
    if diff:
        c, g = row(cr, vs, ts), row(gr, vs, ts)
        sc, sg = top(c, k)[0], top(g, k)[0]
        worst = max([c[y] - c[x] for x in sg - sc for y in sc - sg] + [g[x] - g[y] for x in sg - sc for y in sc - sg])
        if not worst <= NEAR:
            errs.append("S5b b: the first set difference (token %d visit %d) is no near tie: margin %.3g" % (ts, vs, worst))
    # c: every jump has a set difference in its causal past
    minv = []
    m = math.inf
    for t in range(n):
        m = min([m] + [v for (t2, v) in diff if t2 == t])
        minv.append(m)
    jumps, first_jump = [], None
    for v in range(1, nv):
        for t in range(n):
            o, ob = (v * n + t) * w, ((v - 1) * n + t) * w
            d = r01.sqd(cpu[o:o + w], cpu[ob:ob + w])
            nf = r01.sqd(free[o:o + w], cpu[o:o + w])
            rel = math.sqrt(nf / d) if d > 0 else math.inf
            if rel > r01.FLIP_FREE:
                jumps.append((t, v))
                if first_jump is None:
                    nt = r01.sqd(teach[o:o + w], cpu[o:o + w])
                    first_jump = {"visit": v, "token": t, "free_rel": rel, "teacher_rel": math.sqrt(nt / d) if d > 0 else math.inf}
    bad = sorted((t, v) for (t, v) in jumps if not minv[t] <= v)
    if bad:
        errs.append("S5b c: %d free-run jumps with no set difference in their causal past, the first at token %d visit %d" % (len(bad), bad[0][0], bad[0][1]))
    # d: the loop effect before the first set difference
    el, en = eff(ts) if ts > 0 else (math.inf, math.inf)
    if ts < min_clean:
        errs.append("S5b d: %d positions before the first set difference, want >= %d" % (ts, min_clean))
    if not (el <= r01.EFFECT and en <= r01.EFFECT):
        errs.append("S5b d: loop effect %.3g / %.3g over %d positions, want <= %g" % (el, en, ts, r01.EFFECT))
    first = None
    if diff:
        c, g, h = row(cr, vs, ts), row(gr, vs, ts), row(tr, vs, ts)
        sc, ic = top(c, k)
        sg, _ = top(g, k)
        gx, cy = sorted(sg - sc), sorted(sc - sg)
        first = {"token": ts, "visit": vs, "layer": layers[vs] if layers else None, "gpu_only": gx, "cpu_only": cy,
                 "cpu_margins": [c[y] - c[x] for x in gx for y in cy], "gpu_margins": [g[x] - g[y] for x in gx for y in cy],
                 "cpu_cut_gap": c[ic[k - 1]] - c[ic[k]], "router_err": ef[vs][ts], "teacher_set_is_cpu": top(h, k)[0] == sc}
    al, an = eff(n)
    info = {"pass": not errs, "first_set_difference": first, "set_differences": len(diff), "positions_used": ts,
            "teacher": {"router_err_max": et_max, "at": et_at, "set_differences": len(tdiff), "first": tdiff[:4]},
            "window": {"router_err_max": wmax[0], "at": wmax[1:], "router_err_median": quant([x[0] for x in win], 0.5),
                       "router_err_p95": quant([x[0] for x in win], 0.95)},
            "jumps": len(jumps), "first_jump": first_jump, "unexplained_jumps": len(bad),
            "effect": {"logits_rel": el, "nll_rel": en}, "effect_all_positions": {"logits_rel": al, "nll_rel": an}}
    return errs, info


def effect_fn(n, vocab, gl, g1, cl, c1l, gn, g1n, cn, c1n):
    """R01's S5 loop effect over the first m positions (lq_r01_check.short_prompt, effect)."""
    def eff(m):
        eg = [x - y for x, y in zip(gl[:m * vocab], g1[:m * vocab])]
        ec = [x - y for x, y in zip(cl[:m * vocab], c1l[:m * vocab])]
        den = sum(x * x for x in ec)
        el = math.sqrt(r01.sqd(eg, ec) / den) if den > 0 else math.inf
        kk = min(m, n - 1)
        en_g = [x - y for x, y in zip(gn[:kk], g1n[:kk])]
        en_c = [x - y for x, y in zip(cn[:kk], c1n[:kk])]
        dn2 = sum(x * x for x in en_c)
        return el, (math.sqrt(r01.sqd(en_g, en_c) / dn2) if dn2 > 0 else math.inf)
    return eff


def sha(b):
    return hashlib.sha256(b).hexdigest()


def router_receipt(j, nv, name, cfg):
    want = {"visits": nv, "experts": cfg["experts"], "top_k": cfg["top_k"]}
    return [] if j.get("router") == want else ["R0: %s router receipt %r, want %r" % (name, j.get("router"), want)]


def nonfinite(a):
    return len(a) - sum(map(math.isfinite, a))


def load_cpu(q, p, a, n, nv, r00p, cfg):
    """C_<p>_<a>: (errors, files, sha256)."""
    errs, stem = [], os.path.join(q, "C_%s_%s" % (p, a))
    try:
        j = r01.jload(stem + ".json")
        lg, ly, rt = (r01.raw(stem + x) for x in (".logits.f32", ".layers.f32", ".router.f64"))
    except (OSError, ValueError) as x:
        return ["R0: C_%s_%s %r" % (p, a, x)], None, {}
    shas = {"logits.f32": sha(lg), "layers.f32": sha(ly), "router.f64": sha(rt)}
    want = (r00p.get("sha256") or {}).get(a) or {}
    if shas["logits.f32"] != want.get("logits") or shas["layers.f32"] != want.get("layers"):
        errs.append("R0: C_%s_%s logits / layers are not the oracle's (r00.json)" % (p, a))
    errs += router_receipt(j, nv, "C_%s_%s" % (p, a), cfg)
    if len(rt) != 8 * nv * n * cfg["experts"]:
        errs.append("R0: C_%s_%s router size %d" % (p, a, len(rt)))
    cr = f64(rt)
    if nonfinite(cr):
        errs.append("R0: C_%s_%s router has non-finite values" % (p, a))
    return errs, {"json": j, "logits": r01.f32(lg), "layers": r01.f32(ly), "router": cr}, shas


def load_gpu(q, stem, n, nv, want_sha, cfg, files=r01.S_FILES):
    """A GPU run with --router: (errors, files, sha256)."""
    errs, path = [], os.path.join(q, stem)
    try:
        j = r01.jload(path + ".json")
        raw = {e: r01.raw("%s.%s" % (path, e)) for e in files + ("router.f32", "teacher.router.f32")}
    except (OSError, ValueError) as x:
        return ["R0: %s %r" % (stem, x)], None, {}
    shas = {e: sha(b) for e, b in raw.items()}
    for e in files:
        if want_sha.get(e) is None or shas[e] != want_sha[e]:
            errs.append("R0: %s.%s is not the file the receipt judged" % (stem, e))
    errs += router_receipt(j, nv, stem, cfg)
    for e in ("router.f32", "teacher.router.f32"):
        if len(raw[e]) != 4 * nv * n * cfg["experts"]:
            errs.append("R0: %s.%s size %d" % (stem, e, len(raw[e])))
    out = {"json": j, "logits": r01.f32(raw["logits.f32"]), "layers": r01.f32(raw["layers.f32"]),
           "teacher": r01.f32(raw["teacher.layers.f32"]), "router": r01.f32(raw["router.f32"]), "trouter": r01.f32(raw["teacher.router.f32"])}
    if nonfinite(out["router"]) or nonfinite(out["trouter"]):
        errs.append("R0: %s router has non-finite values" % stem)
    return errs, out, shas


def judge(run, cpu, t1, c1, n, nv, t, cfg):
    vocab = len(cpu["logits"]) // n
    eff = effect_fn(n, vocab, run["logits"], t1["logits"], cpu["logits"], c1["logits"], r01.nlls(run["json"]), r01.nlls(t1["json"]),
                    r01.nlls(cpu["json"]), c1["nll"])
    return s5b(n, nv, cfg["width"], cfg["experts"], cfg["top_k"], run["layers"], run["teacher"], cpu["layers"], run["router"], run["trouter"],
               cpu["router"], eff, cfg["min_clean"], layers=r01.order(t))


def prompt_part(q, q00, rd, p, r00, rec, rec2, cfg):
    """R0, P and N for one prompt: (ok, result)."""
    res, errs = {"sha256": {}}, []
    r00p = (r00.get("prompts") or {}).get(p) or {}
    try:
        with open(os.path.join(rd, p + ".ids")) as f:
            ids = [int(x) for x in f.read().split()]
        c1lg = r01.raw(os.path.join(rd, p + ".logits.f32"))
        c1 = {"logits": r01.f32(c1lg), "nll": r01.nlls(r01.jload(os.path.join(q00, p + "_t1.json")))}
        b1 = os.path.join(q, "B_%s_t1" % p)
        t1raw = {e: r01.raw("%s.%s" % (b1, e)) for e in r01.S_FILES}
        t1 = {"json": r01.jload(b1 + ".json"), "logits": r01.f32(t1raw["logits.f32"])}
    except (OSError, ValueError) as x:
        return False, {"errors": ["R0: %s %r" % (p, x)]}
    n = len(ids)
    if sha(c1lg) != ((r00p.get("sha256") or {}).get("t1") or {}).get("logits"):
        errs.append("R0: RD's %s T1 logits are not r00.json's" % p)
    want1 = (((rec.get("prompts") or {}).get(p) or {}).get("sha256") or {}).get("S_t1") or {}
    res["sha256"]["B_t1"] = {e: sha(b) for e, b in t1raw.items()}
    errs += ["R0: B_%s_t1.%s is not R01's file" % (p, e) for e in r01.S_FILES if want1.get(e) is None or res["sha256"]["B_t1"][e] != want1[e]]
    if t1["json"].get("tokens") != ids:
        errs.append("R0: B_%s_t1 tokens" % p)
    res["arms"], res["n"] = {}, {}
    for t in (2, 3):
        a, nv = "t%d" % t, VISITS[t]
        e1, cpu, s1 = load_cpu(q, p, a, n, nv, r00p, cfg)
        res["sha256"]["C_" + a] = s1
        errs += e1
        if cpu is not None and cpu["json"].get("tokens") != ids:
            errs.append("R0: C_%s_%s tokens" % (p, a))
        want = (((rec.get("prompts") or {}).get(p) or {}).get("sha256") or {}).get("S_" + a) or {}
        e2, run, s2 = load_gpu(q, "B_%s_%s" % (p, a), n, nv, want, cfg)
        res["sha256"]["B_" + a] = s2
        errs += e2
        if run is not None and run["json"].get("tokens") != ids:
            errs.append("R0: B_%s_%s tokens" % (p, a))
        if cpu is None or run is None or e1 or e2:
            continue
        e3, info = judge(run, cpu, t1, c1, n, nv, t, cfg)
        res["arms"][a] = info
        errs += ["P %s %s: %s" % (p, a, x) for x in e3]
        for f in FAULTS:
            stem = "N_%s_%s_%s" % (f, p, a)
            wantn = ((((rec2.get("n") or {}).get("%s_%s" % (f, p)) or {}).get("sha256") or {}).get("S_" + a)) or {}
            e4, nr, s4 = load_gpu(q, stem, n, nv, wantn, cfg)
            res["sha256"][stem] = s4
            if nr is not None and (nr["json"].get("loop") or {}).get("fault") != f:
                e4.append("R0: %s names fault %r" % (stem, (nr["json"].get("loop") or {}).get("fault")))
            errs += e4
            if nr is None or e4:
                continue
            e5, ninfo = judge(nr, cpu, t1, c1, n, nv, t, cfg)
            caught = sorted({x.split(":")[0] for x in e5})
            res["n"][stem] = {"caught": caught, "errors": e5, "first_set_difference": ninfo["first_set_difference"],
                              "teacher_router_err_max": ninfo["teacher"]["router_err_max"], "window_router_err_max": ninfo["window"]["router_err_max"],
                              "unexplained_jumps": ninfo["unexplained_jumps"], "positions_used": ninfo["positions_used"]}
            if not e5:
                errs.append("N %s: S5b passes a faulty loop" % stem)
            elif not any(g in UNEXPLAINED for g in caught):
                errs.append("N %s: S5b finds no unexplained deviation (only %s)" % (stem, ", ".join(caught)))
    res["errors"] = errs
    return not errs, res


def check(q, o, q00, rd, r01_json, r02_json, rcs, cfg=None):
    cfg = dict(CFG, **(cfg or {}))
    res = {"thresholds": {"route": ROUTE, "near": NEAR, "flip_free": r01.FLIP_FREE, "min_clean": cfg["min_clean"], "effect": r01.EFFECT,
                          "experts": cfg["experts"], "top_k": cfg["top_k"]}, "faults": list(FAULTS)}
    ok = rcs == "0"
    try:
        r00, rec, rec2 = r01.jload(os.path.join(o, "r00.json")), r01.jload(r01_json), r01.jload(r02_json)
    except (OSError, ValueError) as e:
        r00, rec, rec2 = {}, {}, {}
        res["input_error"] = repr(e)
    if r00.get("verdict") != "PASS" or rec.get("verdict") != "PASS" or rec2.get("verdict") != "PASS":
        ok = False
        res["inputs"] = "r00.json, R01's or R02's receipt does not say PASS"
    res["prompts"] = {}
    for p in r01.PROMPTS:
        good, res["prompts"][p] = prompt_part(q, q00, rd, p, r00, rec, rec2, cfg)
        ok &= good
    try:
        with open(os.path.join(q, "STATUS")) as f:
            st = f.read()
    except OSError:
        st = ""
    lines = re.findall(r" (B p[123] t[123]|C p[123] t[23]|N [a-z]+ p[123] t[23]) rc=(\d+)", st)
    want = sorted(["B %s %s" % (p, a) for p in r01.PROMPTS for a in B_ARMS] + ["C %s t%d" % (p, t) for p in r01.PROMPTS for t in (2, 3)]
                  + ["N %s %s t%d" % (f, p, t) for f in FAULTS for p in r01.PROMPTS for t in (2, 3)])
    runs_ok = sorted(x for x, _ in lines) == want and all(c == "0" for _, c in lines)
    res["runs"] = {"rcs": rcs, "lines": len(lines), "want": len(want), "nonzero": [x for x, c in lines if c != "0"], "ok": runs_ok}
    ok &= runs_ok
    res["verdict"] = "PASS" if ok else "FAIL"
    return res


def main():
    args = sys.argv[1:]
    opt = {}
    for k in ("--oracle", "--r00q", "--ref", "--r01", "--r02", "--rcs", "--out"):
        if k in args:
            i = args.index(k)
            opt[k] = args[i + 1]
            del args[i:i + 2]
    res = check(args[0], opt["--oracle"], opt["--r00q"], opt["--ref"], opt["--r01"], opt["--r02"], opt.get("--rcs", ""))
    text = json.dumps(res, indent=1, sort_keys=True, default=str)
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

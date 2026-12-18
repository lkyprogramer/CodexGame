#!/usr/bin/env python3
"""LQ-R01 fixed-T loop on the GPU session, P0 (contract: docs/07_tasks.md, LQ row, R01, v3.0.206): strict check.

One binary F: qwen4-gpu, with --loop LQ --passes T for the looped arms. Inputs, all read from disk:
  Q    the queue dir (the runs below, STATUS)
  O    the R00 oracle dir (runs/q4/lqref_*): p?_t2 / p?_t3 (.json, .logits.f32, .layers.f32) and R00's r00.json
  Q00  the R00 queue dir: p?_t1.json, the CPU T1 NLLs
  RD   the refd dir: p?.ids; p?.logits.f32 / p?.layers.f32 are the CPU trunk, the same bytes as R00's T1 (checked)
Short part, per Q4-08 prompt p1..p3 (capacity 8192, one launch, --teacher, --generate 32):
  S_<p>_b   trunk (no --loop), teacher RD/p         S_<p>_t1  --passes 1, teacher RD/p
  S_<p>_t2  --passes 2, teacher O/p_t2              S_<p>_t3  --passes 3, teacher O/p_t3
  S0 receipts    tokens = the refd ids; nothing non-finite; file sizes for the run's visits; visits 40 / 40 / 56 / 72;
                 loop receipt (passes, core 12..28, mixers [15, 19, 23, 27], s_hat rms_match, 202 zero LoRA B; none
                 for b); ledger_match; r00.json says PASS and gives the oracle files and RD's p.logits / p.layers
                 (as T1) the sha256 they have
  S1 T1 bypass   t1's logits, layers, stepwise and teacher layers == b's byte for byte; the json too, apart from
                 times, memory and the loop receipt; plan fingerprint 76204551c81776dc
  S2 isolation   teacher-forced visits against the oracle: delta_rel_v = |G_v - R_v| / |R_v - R_(v-1)|, v >= 1:
                 max <= 1e-2, median <= 1e-3 (Q4-08 G1), per prompt and arm (t2, t3)
  S3 free run    against the oracle: mean |dNLL| <= 0.02, max <= 0.1, the same top-1 wherever the oracle's
                 top-1 / top-2 gap >= 0.05 (Q4-08 G2)
  S4 launches    stepwise (one token per launch) == the one-launch logits, byte for byte, for t2 and t3
  S5 loop effect the GPU reproduces what the loop changes, against T1 on each side (GPU t1, CPU RD = R00 T1):
                 logits |(G_T - G_1) - (C_T - C_1)|_F <= EFFECT * |C_T - C_1|_F, and the same for the next-token
                 NLLs (vectors over positions).
                 v3.0.207 (after the v3.0.206 run failed on near-tie MoE routing flips, router gaps 2.8e-5 / 5.4e-6):
                 the positions are those before the first free-run (visit, token) off the oracle by more than 1e-2
                 relative to the visit's update, when the teacher-forced run is within 1e-3 there (a routing flip: the
                 visit is right on the reference's input); at least 4 of them; a jump the teacher-forced run shares fails
Long part (l16: the first 16,384 ids of the longest en e1l job of the Q4-09 plan; l8: its first 8,192):
  L_b16      trunk, capacity 16384, dump visits 3, 39           L_t1_16    T1, the same
  L_t2_16    T2, visits 3, 28, 31, 55                           L_t3_16    T3, visits 3, 44, 47, 71
  L_t3_16_1, L_t3_16_171   T3 at --tmax 1 / 171, visits 44, 47, 71
  L_t1_8, L_t3_8           capacity 8192 on l8, visit 39 / 71 (memory)
  ref47      qwen4-ref --layer 15 --input L_t3_16.L47.in.f32 (CPU, empty state): the third pass's layer-15 visit
  L0 receipts    token count; nothing non-finite; ledger_match; loop receipt; visits, dumped visits, tmax, capacity;
                 file sizes; every kept file of a QSA visit legal (q4_kept.load), none for a GDN visit
  L1 T1 bypass   L_t1_16's files == L_b16's byte for byte; both fingerprints the trunk's
  L2 prelude     visit 3 of L_t2_16 and L_t3_16 == L_b16's
  L3 launches    L_t3_16_1 and L_t3_16_171 == L_t3_16 byte for byte (in, out, attn_in, kept of 44, 47, 71)
  L4 fresh state visit 47 against ref47 by Q4-09b's G5 / G6: delta_rel = |G - R| / |R - in| <= 1e-2; the same kept
                 blocks for >= 97% of tokens, a symmetric difference of at most 4, selection active
  runs           rcs == "0"; one rc=0 line in STATUS for each of the 12 short runs, 8 long runs and ref47
Report only: KL per position, free-run delta_rel per visit, the generated ids, the loop effect on the last visit's
streams, memory per run (session and state bytes; T3 - T1 at 8K and 16K against the v3.0.199 estimate), dump
seconds, sha256 of every file read.
usage: lq_r01_check.py Q --oracle O --r00q Q00 --ref RD --rcs N [--out FILE]; prints the json, then PASS or FAIL.
"""
import array, hashlib, json, math, os, re, statistics, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import q4_kept  # noqa: E402

PROMPTS = ("p1", "p2", "p3")
CORE, LAYERS, MIXERS, ZERO_LORA_B = (12, 28), 40, [15, 19, 23, 27], 202
TRUNK_FP = "76204551c81776dc"
ISO_MAX, ISO_MED, NLL_MEAN, NLL_MAX, GAP = 1e-2, 1e-3, 0.02, 0.1, 0.05
EFFECT = 0.1
FLIP_FREE, FLIP_TEACHER, MIN_CLEAN = 1e-2, 1e-3, 4  # v3.0.207: S5 after a near-tie routing flip
CFG = {"width": 4 * 2048, "hidden": 2048, "c": 4, "k": 512, "l16": 16384, "l8": 8192, "cap_s": 8192, "min_clean": MIN_CLEAN}
G5, G6_SAME, G6_DIFF = 1e-2, 0.97, 4
S_ARMS = {"b": 0, "t1": 1, "t2": 2, "t3": 3}  # passes; 0 is the trunk (no --loop)
S_FILES = ("logits.f32", "layers.f32", "stepwise.f32", "teacher.layers.f32")
L_RUNS = {  # name: (passes, prompt, capacity key, tmax, dumped visits)
    "b16": (0, "l16", "l16", 128, [3, 39]), "t1_16": (1, "l16", "l16", 128, [3, 39]),
    "t2_16": (2, "l16", "l16", 128, [3, 28, 31, 55]), "t3_16": (3, "l16", "l16", 128, [3, 44, 47, 71]),
    "t3_16_1": (3, "l16", "l16", 1, [44, 47, 71]), "t3_16_171": (3, "l16", "l16", 171, [44, 47, 71]),
    "t1_8": (1, "l8", "l8", 128, [39]), "t3_8": (3, "l8", "l8", 128, [71])}
DUMP_EXT = ("in.f32", "out.f32", "attn_in.f32", "kept.u32")
FRESH = ("t3_16", 47, "ref47")
EST_MIB = {"l8": 210, "l16": 322}  # v3.0.199 estimate of T3 - T1
CH = 1 << 20


def jload(path):
    with open(path) as f:
        return json.load(f)


def raw(path):
    with open(path, "rb") as f:
        return f.read()


def f32(b):
    a = array.array("f")
    a.frombytes(b)
    if sys.byteorder != "little":
        a.byteswap()
    return a


def sha_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 22), b""):
            h.update(b)
    return h.hexdigest()


def order(t):
    """Weight layer of each visit at T passes (T = 0: the trunk)."""
    t = max(t, 1)
    return list(range(CORE[1])) + [l for _ in range(1, t) for l in range(*CORE)] + list(range(CORE[1], LAYERS))


def sqd(a, b):
    return sum((x - y) * (x - y) for x, y in zip(a, b))


def lse(v):
    m = max(v)
    return m + math.log(sum(math.exp(x - m) for x in v))


def kl(r, g):
    lr, lg = lse(r), lse(g)
    return sum(math.exp(a - lr) * ((a - lr) - (b - lg)) for a, b in zip(r, g))


def nonfinite(a):
    return len(a) - sum(map(math.isfinite, a))


def strip(x):
    """A json without times, memory and the loop receipt (S1 compares the rest)."""
    if isinstance(x, dict):
        return {k: strip(v) for k, v in x.items() if not k.endswith("seconds") and k not in ("memory", "loop")}
    if isinstance(x, list):
        return [strip(v) for v in x]
    return x


def loop_errors(j, t, name):
    if t == 0:
        return [] if j.get("loop") is None else ["%s: a loop receipt on the trunk run" % name]
    lp = j.get("loop") or {}
    want = {"passes": t, "core": list(CORE), "mixer_layers": MIXERS, "s_hat_mode": "rms_match", "zero_lora_b": ZERO_LORA_B}
    bad = [k for k, v in want.items() if lp.get(k) != v]
    return ["%s: loop receipt fields %s" % (name, bad)] if bad else []


def nlls(j):
    return [p["next_nll"] for p in j["positions"]]


def short_prompt(q, o, q00, rd, p, r00, cfg):
    """S0-S5 for one prompt: (errors, info)."""
    errs, info = [], {"sha256": {}}
    W = cfg["width"]
    try:
        with open(os.path.join(rd, p + ".ids")) as f:
            ids = [int(x) for x in f.read().split()]
        runs = {a: {"json": jload(os.path.join(q, "S_%s_%s.json" % (p, a)))} for a in S_ARMS}
        for a in S_ARMS:
            for e in S_FILES:
                runs[a][e] = raw(os.path.join(q, "S_%s_%s.%s" % (p, a, e)))
        orc = {a: {"json": jload(os.path.join(o, "%s_%s.json" % (p, a))), "logits.f32": raw(os.path.join(o, "%s_%s.logits.f32" % (p, a))),
                   "layers.f32": raw(os.path.join(o, "%s_%s.layers.f32" % (p, a)))} for a in ("t2", "t3")}
        c1 = {"json": jload(os.path.join(q00, "%s_t1.json" % p)), "logits.f32": raw(os.path.join(rd, p + ".logits.f32")),
              "layers.f32": raw(os.path.join(rd, p + ".layers.f32"))}
    except (OSError, ValueError) as e:
        return ["S0 receipts: %r" % e], info
    n = len(ids)
    for a, r in runs.items():
        info["sha256"]["S_" + a] = {e: hashlib.sha256(r[e]).hexdigest() for e in S_FILES}
    # S0
    rs = (r00.get("prompts") or {}).get(p) or {}
    shas = rs.get("sha256") or {}
    for a, src in (("t2", orc["t2"]), ("t3", orc["t3"]), ("t1", c1)):
        for e, k in (("logits.f32", "logits"), ("layers.f32", "layers")):
            if hashlib.sha256(src[e]).hexdigest() != (shas.get(a) or {}).get(k):
                errs.append("S0: the CPU %s %s is not the file r00.json gives" % (a, k))
    if rs.get("errors"):
        errs.append("S0: r00.json has errors for %s" % p)
    V = len(runs["b"]["logits.f32"]) // (4 * n) if n else 0
    for a, t in S_ARMS.items():
        r, j = runs[a], runs[a]["json"]
        nv = len(order(t))
        if j.get("tokens") != ids:
            errs.append("S0: %s tokens differ from the refd ids" % a)
        nf = j.get("nonfinite") or {}
        if not nf or any(v != 0 for v in nf.values()):
            errs.append("S0: %s non-finite %r" % (a, nf))
        if j.get("visits") != nv:
            errs.append("S0: %s has %r visits, want %d" % (a, j.get("visits"), nv))
        errs += loop_errors(j, t, "S0: " + a)
        if (j.get("memory") or {}).get("ledger_match") is not True:
            errs.append("S0: %s ledger_match is not true" % a)
        if len(r["logits.f32"]) != 4 * n * V or len(r["stepwise.f32"]) != 4 * n * V or V == 0:
            errs.append("S0: %s logits / stepwise sizes" % a)
        if len(r["layers.f32"]) != 4 * nv * n * W or len(r["teacher.layers.f32"]) != 4 * nv * n * W:
            errs.append("S0: %s layer sizes for %d visits" % (a, nv))
        if len(((j.get("generate") or {}).get("ids")) or []) != 32:
            errs.append("S0: %s has no 32 generated ids" % a)
    for a, src in (("t2", orc["t2"]), ("t3", orc["t3"]), ("t1", c1)):
        nv = len(order(int(a[1])))
        if src["json"].get("tokens") != ids or len(src["logits.f32"]) != 4 * n * V or len(src["layers.f32"]) != 4 * nv * n * W:
            errs.append("S0: CPU %s tokens or sizes" % a)
    if errs:
        return errs, info
    # S1
    for e in S_FILES:
        if runs["t1"][e] != runs["b"][e]:
            errs.append("S1: t1 %s differs from the trunk's" % e)
    if strip(runs["t1"]["json"]) != strip(runs["b"]["json"]):
        errs.append("S1: t1's json differs from the trunk's beyond times, memory and loop")
    for a in ("b", "t1"):
        if runs[a]["json"].get("plan_fingerprint") != TRUNK_FP:
            errs.append("S1: %s plan fingerprint %r" % (a, runs[a]["json"].get("plan_fingerprint")))
    info["generate"] = {a: runs[a]["json"]["generate"]["ids"] for a in S_ARMS}
    # S2-S5 per looped arm
    per = n * W
    g1, c1l = f32(runs["t1"]["logits.f32"]), f32(c1["logits.f32"])
    g1n, c1n = nlls(runs["t1"]["json"]), nlls(c1["json"])
    arms = {}
    for a in ("t2", "t3"):
        nv = len(order(S_ARMS[a]))
        G, F, R = f32(runs[a]["teacher.layers.f32"]), f32(runs[a]["layers.f32"]), f32(orc[a]["layers.f32"])
        iso, free, event = [], [], None
        for v in range(1, nv):
            num_t = num_f = den = 0.0
            for i in range(n):
                o, ob = (v * n + i) * W, ((v - 1) * n + i) * W
                d = sqd(R[o:o + W], R[ob:ob + W])
                nt, nf = sqd(G[o:o + W], R[o:o + W]), sqd(F[o:o + W], R[o:o + W])
                num_t, num_f, den = num_t + nt, num_f + nf, den + d
                ft = math.sqrt(nf / d) if d > 0 else float("inf")
                if event is None and ft > FLIP_FREE:
                    event = {"visit": v, "layer": order(S_ARMS[a])[v], "token": i, "free_rel": ft, "teacher_rel": math.sqrt(nt / d) if d > 0 else float("inf")}
            iso.append(math.sqrt(num_t / den) if den > 0 else float("inf"))
            free.append(math.sqrt(num_f / den) if den > 0 else float("inf"))
        s2 = max(iso) <= ISO_MAX and statistics.median(iso) <= ISO_MED
        del G, F
        gl, cl = f32(runs[a]["logits.f32"]), f32(orc[a]["logits.f32"])
        gj, cj = runs[a]["json"], orc[a]["json"]
        dn, top_bad, kls = [], [], []
        for i in range(n):
            cp, gp = cj["positions"][i], gj["positions"][i]
            if cp["next_nll"] is not None:
                dn.append(gp["next_nll"] - cp["next_nll"])
            if gp["top"][0][0] != cp["top"][0][0] and cp["top"][0][1] - cp["top"][1][1] >= GAP:
                top_bad.append(i)
            kls.append(kl(cl[i * V:(i + 1) * V], gl[i * V:(i + 1) * V]))
        mad, mx = sum(map(abs, dn)) / len(dn), max(map(abs, dn))
        s3 = mad <= NLL_MEAN and mx <= NLL_MAX and not top_bad
        s4 = runs[a]["stepwise.f32"] == runs[a]["logits.f32"]
        # S5: the loop's effect, GPU against CPU, on the positions before a near-tie routing flip (v3.0.207): the first
        # (visit, token) of the free run off by more than FLIP_FREE is a flip when the teacher-forced run is within
        # FLIP_TEACHER there (the visit is right on the reference's input); that token and every later one are left out.
        flip = event is not None and event["teacher_rel"] <= FLIP_TEACHER
        clean = event["token"] if flip else n

        def effect(m):
            eg = [x - y for x, y in zip(gl[:m * V], g1[:m * V])]
            ec = [x - y for x, y in zip(cl[:m * V], c1l[:m * V])]
            den = sum(x * x for x in ec)
            el = math.sqrt(sqd(eg, ec) / den) if den > 0 else float("inf")
            k = min(m, n - 1)
            en_g = [x - y for x, y in zip(nlls(gj)[:k], g1n[:k])]
            en_c = [x - y for x, y in zip(nlls(cj)[:k], c1n[:k])]
            dn2 = sum(x * x for x in en_c)
            return el, (math.sqrt(sqd(en_g, en_c) / dn2) if dn2 > 0 else float("inf")), (math.sqrt(den / len(ec)) if ec else None), en_c

        eff_l_all, eff_n_all, _, _ = effect(n)
        eff_l, eff_n, c_rms, en_c = effect(clean)
        s5 = (event is None or flip) and clean >= cfg["min_clean"] and eff_l <= EFFECT and eff_n <= EFFECT
        # report: the loop effect on the last visit's streams
        last_g, last_c = f32(runs[a]["layers.f32"][4 * (nv - 1) * per:]), f32(orc[a]["layers.f32"][4 * (nv - 1) * per:])
        b_g, b_c = f32(runs["t1"]["layers.f32"][4 * (LAYERS - 1) * per:]), f32(c1["layers.f32"][4 * (LAYERS - 1) * per:])
        sg = [x - y for x, y in zip(last_g, b_g)]
        sc = [x - y for x, y in zip(last_c, b_c)]
        dsc = sum(x * x for x in sc)
        arms[a] = {"s2": {"pass": s2, "delta_rel_max": max(iso), "delta_rel_median": statistics.median(iso), "worst_visit": 1 + iso.index(max(iso)),
                          "teacher_delta_rel": [None] + [float("%.3g" % x) for x in iso], "free_delta_rel": [None] + [float("%.3g" % x) for x in free]},
                   "s3": {"pass": s3, "mean_abs_dnll": mad, "max_abs_dnll": mx, "top1_mismatch_beyond_gap": top_bad,
                          "top1_agree": sum(gj["positions"][i]["top"][0][0] == cj["positions"][i]["top"][0][0] for i in range(n)),
                          "kl_mean": sum(kls) / n, "kl_max": max(kls)},
                   "s4": {"pass": s4},
                   "s5": {"pass": s5, "logits_rel": eff_l, "nll_rel": eff_n, "cpu_effect_logits_rms": c_rms, "first_jump": event, "flip": flip,
                          "positions_used": clean, "all_positions": {"logits_rel": eff_l_all, "nll_rel": eff_n_all},
                          "cpu_effect_mean_abs_nll": sum(map(abs, en_c)) / len(en_c) if en_c else None},
                   "report": {"last_visit_effect_rel": math.sqrt(sqd(sg, sc) / dsc) if dsc > 0 else None}}
        for g, ok in (("S2", s2), ("S3", s3), ("S4", s4), ("S5", s5)):
            if not ok:
                errs.append("%s: %s fails" % (g, a))
    info["arms"] = arms
    info["report"] = {"b_stepwise_bitwise": runs["b"]["stepwise.f32"] == runs["b"]["logits.f32"]}
    return errs, info


def chunks(path):
    with open(path, "rb") as f:
        while True:
            b = f.read(4 * CH)
            if not b:
                return
            yield f32(b)


def stream_nonfinite(path):
    return sum(nonfinite(a) for a in chunks(path))


def long_part(q, cfg):
    errs, info = [], {"runs": {}, "sha256": {}}
    W, H = cfg["width"], cfg["hidden"]
    js = {}
    for name, (t, pr, capk, tmax, vis) in L_RUNS.items():
        try:
            j = jload(os.path.join(q, "L_%s.json" % name))
        except (OSError, ValueError) as e:
            errs.append("L0: %s receipt: %r" % (name, e))
            continue
        js[name] = j
        n, ly = cfg[pr], order(t)
        e0 = []
        if j.get("tokens") != n or j.get("capacity") != cfg[capk] or j.get("tmax") != tmax or j.get("layers") != vis or j.get("visits") != len(ly):
            e0.append("tokens / capacity / tmax / layers / visits %r" % ([j.get(k) for k in ("tokens", "capacity", "tmax", "layers", "visits")],))
        if j.get("nonfinite") != 0:
            e0.append("non-finite %r" % j.get("nonfinite"))
        if (j.get("memory") or {}).get("ledger_match") is not True:
            e0.append("ledger_match is not true")
        e0 += loop_errors(j, t, "receipt")
        sh = {}
        for v in vis:
            for ext in DUMP_EXT:
                path = os.path.join(q, "L_%s.L%d.%s" % (name, v, ext))
                qsa = q4_kept.is_qsa(ly[v])
                if ext == "kept.u32":
                    if not qsa:
                        if os.path.exists(path):
                            e0.append("a kept file for GDN visit %d" % v)
                        continue
                    sets, probs = q4_kept.load(path, n, cfg["c"], cfg["k"])
                    if sets is None:
                        e0.append("visit %d kept: %s" % (v, probs[:3]))
                        continue
                    del sets
                elif not os.path.exists(path) or os.path.getsize(path) != 4 * n * (H if ext == "attn_in.f32" else W):
                    e0.append("visit %d %s missing or wrong size" % (v, ext))
                    continue
                sh["L%d.%s" % (v, ext)] = sha_file(path)
        if not ((j.get("loop") is None) == (t == 0)):
            e0.append("loop receipt presence")
        info["sha256"][name] = sh
        info["runs"][name] = {"dump_seconds": j.get("dump_seconds"), "plan_fingerprint": j.get("plan_fingerprint"),
                              "state_allocated": (j.get("memory") or {}).get("state_allocated"),
                              "used": {u.get("mark"): u.get("used") for u in ((j.get("memory") or {}).get("used") or [])}}
        memf = os.path.join(q, "L_%s.mem" % name)
        if os.path.exists(memf):
            vals = [int(x) for x in open(memf).read().split() if x.isdigit()]
            info["runs"][name]["peak_mib"] = max(vals) if vals else None
        errs += ["L0: %s %s" % (name, e) for e in e0]
    if errs:
        return errs, info
    sh = info["sha256"]
    # L1
    if sh["t1_16"] != sh["b16"]:
        errs.append("L1: T1 dumps differ from the trunk's")
    for name in ("b16", "t1_16"):
        if js[name].get("plan_fingerprint") != TRUNK_FP:
            errs.append("L1: %s plan fingerprint %r" % (name, js[name].get("plan_fingerprint")))
    # L2
    for name in ("t2_16", "t3_16"):
        if any(sh[name].get("L3." + e) != sh["b16"].get("L3." + e) for e in DUMP_EXT):
            errs.append("L2: %s visit 3 differs from the trunk's" % name)
    # L3
    for name in ("t3_16_1", "t3_16_171"):
        diff = sorted(k for k in sh[name] if sh[name][k] != sh["t3_16"].get(k))
        if diff or set(sh[name]) != {k for k in sh["t3_16"] if not k.startswith("L3.")}:
            errs.append("L3: %s differs from t3_16: %s" % (name, diff[:6]))
    # L4
    run, v, ref = FRESH
    n = cfg[L_RUNS[run][1]]
    pin, pg = os.path.join(q, "L_%s.L%d.in.f32" % (run, v)), os.path.join(q, "L_%s.L%d.out.f32" % (run, v))
    pr = os.path.join(q, "%s.layer.f32" % ref)
    l4 = {}
    if not os.path.exists(pr) or os.path.getsize(pr) != 4 * n * W or stream_nonfinite(pr):
        errs.append("L4: %s missing, wrong size or non-finite" % os.path.basename(pr))
    else:
        num = den = 0.0
        for a, g, r in zip(chunks(pin), chunks(pg), chunks(pr)):
            num, den = num + sqd(g, r), den + sqd(r, a)
        dr = math.sqrt(num / den) if den > 0 else float("inf")
        ka, pa = q4_kept.load(os.path.join(q, "L_%s.L%d.kept.u32" % (run, v)), n, cfg["c"], cfg["k"])
        kb, pb = q4_kept.load(os.path.join(q, "%s.kept.u32" % ref), n, cfg["c"], cfg["k"])
        if ka is None or kb is None:
            g6 = {"pass": False, "problems": {"gpu": pa, "ref": pb}}
        else:
            g6 = q4_kept.compare(ka, kb, G6_SAME, G6_DIFF)
            g6.pop("_diff")
        l4 = {"delta_rel": dr, "g5": dr <= G5, "g6": g6, "ref_sha256": {"layer.f32": sha_file(pr), "kept.u32": sha_file(os.path.join(q, "%s.kept.u32" % ref))}}
        if not (l4["g5"] and g6["pass"]):
            errs.append("L4: fresh-state visit %d fails (delta_rel %.3g, G6 %s)" % (v, dr, g6["pass"]))
    info["l4"] = l4
    # report: memory against the estimate, T3 - T1
    mem = {}
    for pr_, a, b in (("l8", "t1_8", "t3_8"), ("l16", "t1_16", "t3_16")):
        ra, rb = info["runs"][a], info["runs"][b]
        try:
            d_state = (rb["state_allocated"] - ra["state_allocated"]) / 2 ** 20
            d_sess = ((rb["used"]["session"] - rb["used"]["weights"]) - (ra["used"]["session"] - ra["used"]["weights"])) / 2 ** 20
        except (TypeError, KeyError):
            d_state = d_sess = None
        mem[pr_] = {"state_mib_t3_minus_t1": d_state, "session_mib_t3_minus_t1": d_sess, "estimate_mib": EST_MIB[pr_]}
    info["memory"] = mem
    return errs, info


def check(q, o, q00, rd, rcs, cfg=None):
    cfg = dict(CFG, **(cfg or {}))
    res = {"thresholds": {"iso_max": ISO_MAX, "iso_median": ISO_MED, "nll_mean": NLL_MEAN, "nll_max": NLL_MAX, "gap": GAP, "effect": EFFECT, "flip_free": FLIP_FREE, "flip_teacher": FLIP_TEACHER, "min_clean": cfg["min_clean"],
                          "g5": G5, "g6_same": G6_SAME, "g6_max_diff": G6_DIFF}, "prompts": {}}
    ok = rcs == "0"
    try:
        r00 = jload(os.path.join(o, "r00.json"))
    except (OSError, ValueError) as e:
        r00 = {}
        res["r00_error"] = repr(e)
    if r00.get("verdict") != "PASS":
        ok = False
        res["r00"] = "r00.json does not say PASS"
    for p in PROMPTS:
        errs, info = short_prompt(q, o, q00, rd, p, r00, cfg)
        res["prompts"][p] = {"errors": errs, **info}
        ok &= not errs
    errs, info = long_part(q, cfg)
    res["long"] = {"errors": errs, **info}
    ok &= not errs
    try:
        with open(os.path.join(q, "STATUS")) as f:
            st = f.read()
    except OSError:
        st = ""
    lines = re.findall(r" ((?:S p[123] (?:b|t1|t2|t3))|(?:L [a-z0-9_]+)|ref47) rc=(\d+)", st)
    want = sorted(["S %s %s" % (p, a) for p in PROMPTS for a in S_ARMS] + ["L " + x for x in L_RUNS] + ["ref47"])
    runs_ok = sorted(x for x, _ in lines) == want and all(c == "0" for _, c in lines)
    res["runs"] = {"rcs": rcs, "lines": len(lines), "nonzero": [x for x, c in lines if c != "0"], "ok": runs_ok}
    ok &= runs_ok
    res["verdict"] = "PASS" if ok else "FAIL"
    return res


def main():
    args = sys.argv[1:]
    opt = {}
    for k in ("--oracle", "--r00q", "--ref", "--rcs", "--out"):
        if k in args:
            i = args.index(k)
            opt[k] = args[i + 1]
            del args[i:i + 2]
    res = check(args[0], opt["--oracle"], opt["--r00q"], opt["--ref"], opt.get("--rcs", ""))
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

#!/usr/bin/env python3
"""Q4-14d strict check: P1 prefill on tensor cores (queue 2026-12-06r; contract docs/07_tasks.md, Q4 row, Q4-14d).

One binary F (ASTRAL_P1_PREFILL, default off; GPU greedy, Q4-14b grouping and Q4-14c sorting on). Arms: p0 (unset) and
p1 (ASTRAL_P1_PREFILL=all). Reads the queue directory and writes one receipt (tmp, fsync, rename); the last line printed
is the verdict.
  K     F's selftest: no FAIL line; 2 q4_argmax_rows, 15 grouped, 12 sorted, TF32_CASES astral_gemm_bf16_tf32 and
        MOE_CASES P1 routed-expert cases PASS.
  X, R, M as in q4_14a_check with P1 off: PW05's and R8's sha256, Q4-13M's C rounds (P0 is unchanged).
  S     ROUNDS rounds per prompt of both arms, DFlash2 --n 192: greedy "gpu", moe_group and moe_sort true, p1_prefill
        "off" / "all", commit mode StateOnly, gemv_shared [8, 2048]. p0: plain and spec tokens and rounds as Q4-13's.
        p1: N plain tokens, the same in every round; spec equal to plain.
  P     ROUNDS rounds of both arms on LONG (q4_14c_prompts.py; DFlash2 --n P_N): the same fields; per prompt and arm the
        same P_N plain tokens in every round, spec equal to plain.
  E     XM E1 (the Q4-09 kept jobs) through xm-score, once per arm. Every Q4-09 item in each, its window sha256 and first
        scored byte as Q4-09's, reconstruct_ok, finite NLLs; p0's token NLLs bit for bit Q4-09's; p1's differ somewhere.
  Quality (E): per group (as Q4-09's bpb table) the ratio of p1's to p0's summed NLL within 1 +- GROUP_TOL, and over all
        items that ratio's paired bootstrap 95% upper bound (BOOT resamples of the items, seed SEED) at most
        1 + POOLED_TOL. Outside either: FAIL (P1 must not cost quality).
  Speed: per prompt the median over the rounds of t(p0) / t(p1) for the plain prefill: at least SPEEDUP on l, e3_8k and
        e3_12k; the plain decode per returned token of a1 a2 a3 l: median of 1 - t(p1) / t(p0) at least DECODE_GAIN.
        Correct and good enough but not faster: NO_BENEFIT.
  runs  every expected STATUS line once, rc 0, and the queue's rcs 0.
"""
import json
import math
import os
import random
import re
import statistics
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lq_pw04_check as pw4  # noqa: E402
import q4_14a_check as a  # noqa: E402
import q4_14b_check as b  # noqa: E402
import q4_14c_check as c  # noqa: E402

PROMPTS = a.PROMPTS
LONG = c.LONG
N = a.N
P_N = c.P_N
ROUNDS = 3
SPEEDUP = 1.7
DECODE_GAIN = -0.01
GROUP_TOL = 0.01
POOLED_TOL = 0.0025
BOOT = 2000
SEED = 1414
TF32_CASES = 15
MOE_CASES = 6
ARMS = {"p0": "off", "p1": "all"}
RUN_RE = re.compile(r" (K selftest|X [sl]|R p\d|M (?:a1|a2|a3|l)|S (?:a1|a2|a3|l) p[01] r\d|P e3_(?:8k|12k) p[01] r\d|E p[01]) rc=(\d+)")


def run_names():
    names = ["K selftest"] + ["X %s" % p for p in a.X_PROMPTS] + ["R %s" % p for p in pw4.R_PROMPTS] + ["M %s" % p for p in PROMPTS]
    names += ["S %s %s r%d" % (p, arm, k) for k in range(1, ROUNDS + 1) for p in PROMPTS for arm in ARMS]
    names += ["P %s %s r%d" % (p, arm, k) for k in range(1, ROUNDS + 1) for p in LONG for arm in ARMS]
    names += ["E %s" % arm for arm in ARMS]
    return names


def check_kernel(q):
    errs = c.check_kernel(q)
    st = pw4.text(os.path.join(q, "K_selftest.log"))
    for pat, want, what in ((r"^PASS\s+astral_gemm_bf16_tf32\s", TF32_CASES, "astral_gemm_bf16_tf32"),
                            (r"^PASS\s+q4 P1 routed experts \(launch_mma\)\s", MOE_CASES, "P1 routed-expert")):
        n = len(re.findall(pat, st, re.M))
        if n != want:
            errs.append("selftest: %d %s PASS lines, want %d" % (n, what, want))
    return errs


def field_errors(name, j, p1):
    errs = []
    if j.get("greedy") != "gpu" or j.get("moe_group") is not True or j.get("moe_sort") is not True or j.get("p1_prefill") != p1:
        errs.append("%s: greedy %r, moe_group %r, moe_sort %r, p1_prefill %r, want gpu, True, True, %r"
                    % (name, j.get("greedy"), j.get("moe_group"), j.get("moe_sort"), j.get("p1_prefill"), p1))
    if j.get("commit_mode") != "StateOnly" or j.get("gemv_shared") != a.SHARED:
        errs.append("%s: commit_mode %r, gemv_shared %r" % (name, j.get("commit_mode"), j.get("gemv_shared")))
    return errs


def check_runs(q, prompts, n, stem, ref):
    """S or P receipts; ref(p) gives Q4-13's (tokens, rounds) for p0 or None. Returns errors and timings."""
    errs, t = [], {}
    for p in prompts:
        t[p] = {arm: {} for arm in ARMS}
        want = None
        if ref:
            try:
                want = ref(p)
            except (OSError, ValueError, KeyError, TypeError) as e:
                errs.append("Q4-13 S_%s: %s" % (p, e))
                continue
        first = {}
        for k in range(1, ROUNDS + 1):
            for arm, p1 in ARMS.items():
                name = "%s_%s_%s_r%d" % (stem, p, arm, k)
                try:
                    j = pw4.jload(os.path.join(q, name + ".json"))
                except (OSError, ValueError) as e:
                    errs.append("%s: %s" % (name, e))
                    continue
                e = field_errors(name, j, p1)
                pl, sp = j.get("plain") or {}, j.get("spec") or {}
                toks = pl.get("tokens")
                if not isinstance(toks, list) or len(toks) != n:
                    e.append("%s: %r plain tokens, want %d" % (name, len(toks) if isinstance(toks, list) else toks, n))
                elif arm not in first:
                    first[arm] = toks
                elif toks != first[arm]:
                    e.append("%s: plain tokens differ from the arm's other rounds" % name)
                if sp.get("tokens") != toks:
                    e.append("%s: spec tokens differ from plain" % name)
                if pl.get("steps") != n - 1:
                    e.append("%s: plain steps %r" % (name, pl.get("steps")))
                if arm == "p0" and want is not None:
                    if toks != want[0]:
                        e.append("%s: plain tokens differ from Q4-13's" % name)
                    if pw4.rounds_of(sp) != want[1]:
                        e.append("%s: rounds differ from Q4-13's" % name)
                errs += e
                if not e:
                    t[p][arm][k] = c.timing(j, n - 1)
    return errs, t


def group_of(item):
    parts = item.split("/")
    return "/".join(parts[:2]) if parts[0] == "e1s" else "/".join(parts[:2] + parts[3:4])


def nll_sum(row):
    return math.fsum(row["token_nll"])


def check_e(q, q409):
    errs = []
    try:
        ref = {r["item"]: r for r in map(json.loads, [l for l in pw4.text(os.path.join(q409, "e1.jsonl")).splitlines() if l.strip()])}
    except (OSError, ValueError, KeyError) as e:
        return ["Q4-09 e1.jsonl: %s" % e], None
    rows = {}
    for arm in ARMS:
        path = os.path.join(q, "E_%s.jsonl" % arm)
        try:
            rows[arm] = {r["item"]: r for r in map(json.loads, [l for l in pw4.text(path).splitlines() if l.strip()])}
        except (OSError, ValueError, KeyError) as e:
            errs.append("E_%s: %s" % (arm, e))
            continue
        got = rows[arm]
        if set(got) != set(ref):
            errs.append("E_%s: %d items, %d missing, %d extra" % (arm, len(got), len(set(ref) - set(got)), len(set(got) - set(ref))))
        for it in sorted(set(got) & set(ref)):
            r, w = got[it], ref[it]
            nl = r.get("token_nll")
            if not isinstance(nl, list) or not nl or not all(isinstance(v, (int, float)) and math.isfinite(v) for v in nl):
                errs.append("E_%s %s: token NLLs missing or not finite" % (arm, it))
                continue
            if r.get("reconstruct_ok") is not True or r.get("window_sha256") != w.get("window_sha256") or r.get("first_scored_byte") != w.get("first_scored_byte"):
                errs.append("E_%s %s: window or reconstruction differs from Q4-09's" % (arm, it))
            if len(nl) != len(w["token_nll"]):
                errs.append("E_%s %s: %d token NLLs, Q4-09 has %d" % (arm, it, len(nl), len(w["token_nll"])))
            elif arm == "p0" and nl != w["token_nll"]:
                errs.append("E_p0 %s: token NLLs differ from Q4-09's" % it)
    if errs or len(rows) != 2:
        return errs, None
    items = sorted(ref)
    if all(rows["p1"][it]["token_nll"] == rows["p0"][it]["token_nll"] for it in items):
        return ["E_p1: every token NLL equals p0's (P1 did not run)"], None
    s0, s1 = {it: nll_sum(rows["p0"][it]) for it in items}, {it: nll_sum(rows["p1"][it]) for it in items}
    groups = {}
    for it in items:
        g = groups.setdefault(group_of(it), [0.0, 0.0, 0])
        g[0] += s0[it]
        g[1] += s1[it]
        g[2] += 1
    tab = {g: {"items": v[2], "nll_p0": v[0], "nll_p1": v[1], "ratio": v[1] / v[0]} for g, v in sorted(groups.items())}
    pooled = math.fsum(s1.values()) / math.fsum(s0.values())
    rng = random.Random(SEED)
    boots = []
    for _ in range(BOOT):
        pick = [items[rng.randrange(len(items))] for _ in items]
        boots.append(math.fsum(s1[i] for i in pick) / math.fsum(s0[i] for i in pick))
    boots.sort()
    lo, hi = boots[int(0.025 * BOOT)], boots[int(math.ceil(0.975 * BOOT)) - 1]
    toks = [(x, y) for it in items for x, y in zip(rows["p0"][it]["token_nll"], rows["p1"][it]["token_nll"])]
    info = {"groups": tab, "pooled_ratio": pooled, "pooled_ci95": [lo, hi], "items": len(items), "tokens": len(toks),
            "mean_abs_token_delta": math.fsum(abs(y - x) for x, y in toks) / len(toks),
            "share_tokens_delta_over_0_05": sum(1 for x, y in toks if abs(y - x) > 0.05) / len(toks)}
    info["quality_pass"] = all(abs(v["ratio"] - 1) <= GROUP_TOL for v in tab.values()) and hi <= 1 + POOLED_TOL
    return [], info


def check(q, q13, q13m, r8, pw05, q409, rcs):
    res = {"thresholds": {"speedup": SPEEDUP, "decode_gain": DECODE_GAIN, "group_tol": GROUP_TOL, "pooled_tol": POOLED_TOL,
                          "boot": BOOT, "seed": SEED, "rounds": ROUNDS, "p_n": P_N, "tf32_cases": TF32_CASES, "moe_cases": MOE_CASES}}
    kerr = check_kernel(q)
    xerr, res["x_sha256"] = a.check_txn(q, pw05)
    rerr, res["r_sha256"] = a.check_regression(q, r8)
    merr = a.check_m(q, q13, q13m)
    serr, ts = check_runs(q, PROMPTS, N, "S", lambda p: a.q13_ref(q13, p))
    perr, tp = check_runs(q, LONG, P_N, "P", None)
    eerr, res["quality"] = check_e(q, q409)
    res["report"] = {p: {arm: {key: pw4.med([x[key] for x in tt[p][arm].values()]) for key in ("plain_prefill", "spec_prefill", "plain", "spec")}
                         for arm in ARMS} for tt in (ts, tp) for p in tt}
    speed = None
    if not serr and not perr:
        sp_ = {}
        for tt, ps in ((ts, PROMPTS), (tp, LONG)):
            for p in ps:
                r = [tt[p]["p0"][k]["plain_prefill"] / tt[p]["p1"][k]["plain_prefill"] for k in range(1, ROUNDS + 1)]
                d = [1 - tt[p]["p1"][k]["plain"] / tt[p]["p0"][k]["plain"] for k in range(1, ROUNDS + 1)] if tt is ts else None
                sp_[p] = {"prefill_speedup": {"per_round": r, "median": statistics.median(r)}}
                if d:
                    sp_[p]["plain_decode_gain"] = {"per_round": d, "median": statistics.median(d)}
        speed = sp_
    res["speed"] = speed
    speed_ok = bool(speed) and all(speed[p]["prefill_speedup"]["median"] >= SPEEDUP for p in ("l",) + LONG) \
        and all(speed[p]["plain_decode_gain"]["median"] >= DECODE_GAIN for p in PROMPTS)
    sts = pw4.text(os.path.join(q, "STATUS"))
    got = {}
    for n_, rc in RUN_RE.findall(sts):
        got.setdefault(n_, []).append(rc)
    want = run_names()
    runerr = ["run %s: %r" % (n_, got.get(n_)) for n_ in want if got.get(n_) != ["0"]]
    runerr += ["unexpected run line %s" % n_ for n_ in got if n_ not in want]
    if str(rcs) != "0":
        runerr.append("queue rcs %r" % rcs)
    res["peak_mib"] = dict(re.findall(r" ([MSPE] [\w ]+?) rc=0 peak (\d+) MiB", sts))
    res["runs"] = {"want": len(want), "lines": sum(len(v) for v in got.values()), "ok": not runerr}
    res["errors"] = {"kernel": kerr, "txn": xerr, "regression": rerr, "mtp": merr, "speed_runs": serr, "long_runs": perr, "xm": eerr, "runs": runerr}
    res["speed_pass"] = speed_ok
    exact = not any(res["errors"].values())
    quality = bool(res["quality"]) and res["quality"]["quality_pass"]
    res["verdict"] = ("PASS" if speed_ok else "NO_BENEFIT") if exact and quality else "FAIL"
    return res


def main():
    args = sys.argv[1:]
    opt = {}
    for k in ("--q13", "--q13m", "--r8", "--pw05", "--q409", "--rcs", "--out"):
        if k not in args:
            sys.exit("usage: q4_14d_check.py <queue dir> --q13 d --q13m d --r8 d --pw05 f --q409 d --rcs n --out f")
        i = args.index(k)
        opt[k] = args[i + 1]
        del args[i:i + 2]
    res = check(args[0], opt["--q13"], opt["--q13m"], opt["--r8"], opt["--pw05"], opt["--q409"], opt["--rcs"])
    tmp = opt["--out"] + ".tmp"
    with open(tmp, "w") as f:
        json.dump(res, f, indent=1, sort_keys=True)
        f.flush()
        os.fsync(f.fileno())
    os.rename(tmp, opt["--out"])
    for e in [e for v in res["errors"].values() for e in v][:40]:
        print(e)
    print(res["verdict"])
    return 0 if res["verdict"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())

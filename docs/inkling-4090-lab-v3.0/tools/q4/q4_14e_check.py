#!/usr/bin/env python3
"""Q4-14e strict check: the gated-residual mix in token tiles (queue 2026-12-07a; contract docs/07_tasks.md, Q4 row,
Q4-14e).

One binary F (qwen4.cu astral_q4_hc_mix_tiled, Qwen4Ops::set_hc_tile, ASTRAL_HC_TILE, on by default; GPU greedy, Q4-14b's
grouping and Q4-14c's sorting on; P1 prefill off by default). Arms: off (ASTRAL_HC_TILE=0) and on (unset). Reads the queue
directory and writes one receipt (tmp, fsync, rename); the last line printed is the verdict.
  K     F's selftest: no FAIL line; the Q4-14d cases and TILE_CASES astral_q4_hc_mix_tiled cases PASS.
  X, R, M as in q4_14a_check (P0; their launches take the tiled mix): PW05's and R8's sha256, Q4-13M's C rounds.
  S     ROUNDS rounds per prompt of both arms, DFlash2 --n 192, P0: greedy "gpu", moe_group and moe_sort true,
        p1_prefill "off", hc_tile false / true, commit mode StateOnly, gemv_shared [8, 2048]; plain and spec tokens and
        rounds as Q4-13's.
  P     P_ROUNDS rounds of both arms on LONG, DFlash2 --n P_N, P0: the same fields; plain tokens Q4-14c's (its P runs),
        spec equal to plain.
  Q     P_ROUNDS rounds of both arms on Q_PROMPTS with ASTRAL_P1_PREFILL=all, --n P_N: p1_prefill "all"; plain tokens the
        first P_N of Q4-14d's p1 runs (S for l, P for the long prompts), spec equal to plain.
  Speed (C0): per prompt the median over the rounds of 1 - t(on) / t(off). P0: the plain prefill (ms) of l and of each
        long prompt gains at least GAIN; the spec and the plain decode (ms per returned token) of a1 a2 a3 l at least
        DECODE_GAIN (not slower). P1 (Q): the plain prefill of each Q prompt gains at least P1_GAIN. Correct but not
        faster: NO_BENEFIT.
  runs  every expected STATUS line once, rc 0, and the queue's rcs 0.
"""
import json
import os
import re
import statistics
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lq_pw04_check as pw4  # noqa: E402
import q4_14a_check as a  # noqa: E402
import q4_14c_check as c  # noqa: E402
import q4_14d_check as d  # noqa: E402

PROMPTS = a.PROMPTS
LONG = c.LONG
Q_PROMPTS = ("l", "e3_12k")
N = a.N
P_N = c.P_N
ROUNDS = 5
P_ROUNDS = 3
GAIN = 0.05
P1_GAIN = 0.10
DECODE_GAIN = -0.01
TILE_CASES = 10
ARMS = {"off": False, "on": True}
RUN_RE = re.compile(r" (K selftest|X [sl]|R p\d|M (?:a1|a2|a3|l)|S (?:a1|a2|a3|l) (?:off|on) r\d|[PQ] (?:l|e3_8k|e3_12k) (?:off|on) r\d) rc=(\d+)")


def run_names():
    names = ["K selftest"] + ["X %s" % p for p in a.X_PROMPTS] + ["R %s" % p for p in pw4.R_PROMPTS] + ["M %s" % p for p in PROMPTS]
    names += ["S %s %s r%d" % (p, arm, k) for k in range(1, ROUNDS + 1) for p in PROMPTS for arm in ARMS]
    names += ["P %s %s r%d" % (p, arm, k) for k in range(1, P_ROUNDS + 1) for p in LONG for arm in ARMS]
    names += ["Q %s %s r%d" % (p, arm, k) for k in range(1, P_ROUNDS + 1) for p in Q_PROMPTS for arm in ARMS]
    return names


def check_kernel(q):
    errs = d.check_kernel(q)
    st = pw4.text(os.path.join(q, "K_selftest.log"))
    n = len(re.findall(r"^PASS\s+astral_q4_hc_mix_tiled\s", st, re.M))
    if n != TILE_CASES:
        errs.append("selftest: %d astral_q4_hc_mix_tiled PASS lines, want %d" % (n, TILE_CASES))
    return errs


def field_errors(name, j, tile, p1):
    errs = []
    if j.get("greedy") != "gpu" or j.get("moe_group") is not True or j.get("moe_sort") is not True:
        errs.append("%s: greedy %r, moe_group %r, moe_sort %r" % (name, j.get("greedy"), j.get("moe_group"), j.get("moe_sort")))
    if j.get("hc_tile") is not tile or j.get("p1_prefill") != p1:
        errs.append("%s: hc_tile %r, p1_prefill %r, want %r, %r" % (name, j.get("hc_tile"), j.get("p1_prefill"), tile, p1))
    if j.get("commit_mode") != "StateOnly" or j.get("gemv_shared") != a.SHARED:
        errs.append("%s: commit_mode %r, gemv_shared %r" % (name, j.get("commit_mode"), j.get("gemv_shared")))
    return errs


def ref_tokens(path, n):
    j = pw4.jload(path)
    toks = (j.get("plain") or {}).get("tokens")
    if not isinstance(toks, list) or len(toks) < n:
        raise ValueError("%s: fewer than %d plain tokens" % (path, n))
    return toks[:n]


def check_runs(q, stem, prompts, rounds, n, p1, ref):
    """ref(p) gives (tokens, rounds or None). Returns errors and timings."""
    errs, t = [], {}
    for p in prompts:
        t[p] = {arm: {} for arm in ARMS}
        try:
            want, want_rounds = ref(p)
        except (OSError, ValueError, KeyError, TypeError) as e:
            errs.append("%s %s reference: %s" % (stem, p, e))
            continue
        for k in range(1, rounds + 1):
            for arm, tile in ARMS.items():
                name = "%s_%s_%s_r%d" % (stem, p, arm, k)
                try:
                    j = pw4.jload(os.path.join(q, name + ".json"))
                except (OSError, ValueError) as e:
                    errs.append("%s: %s" % (name, e))
                    continue
                e = field_errors(name, j, tile, p1)
                pl, sp = j.get("plain") or {}, j.get("spec") or {}
                if pl.get("tokens") != want or len(want) != n:
                    e.append("%s: plain tokens differ from the reference" % name)
                if sp.get("tokens") != pl.get("tokens"):
                    e.append("%s: spec tokens differ from plain" % name)
                if want_rounds is not None and pw4.rounds_of(sp) != want_rounds:
                    e.append("%s: rounds differ from Q4-13's" % name)
                if pl.get("steps") != n - 1:
                    e.append("%s: plain steps %r" % (name, pl.get("steps")))
                errs += e
                if not e:
                    t[p][arm][k] = c.timing(j, n - 1)
    return errs, t


def check(q, q13, q13m, r8, pw05, q14c, q14d, rcs):
    res = {"thresholds": {"gain": GAIN, "p1_gain": P1_GAIN, "decode_gain": DECODE_GAIN, "rounds": ROUNDS, "p_rounds": P_ROUNDS, "p_n": P_N, "tile_cases": TILE_CASES}}
    kerr = check_kernel(q)
    xerr, res["x_sha256"] = a.check_txn(q, pw05)
    rerr, res["r_sha256"] = a.check_regression(q, r8)
    merr = a.check_m(q, q13, q13m)
    serr, ts = check_runs(q, "S", PROMPTS, ROUNDS, N, "off", lambda p: a.q13_ref(q13, p))
    perr, tp = check_runs(q, "P", LONG, P_ROUNDS, P_N, "off", lambda p: (ref_tokens(os.path.join(q14c, "P_%s_on_r1.json" % p), P_N), None))
    qref = lambda p: (ref_tokens(os.path.join(q14d, ("S_%s_p1_r1.json" if p in PROMPTS else "P_%s_p1_r1.json") % p), P_N), None)
    qerr, tq = check_runs(q, "Q", Q_PROMPTS, P_ROUNDS, P_N, "all", qref)
    res["report"] = {stem: {p: {arm: {key: pw4.med([x[key] for x in tt[p][arm].values()]) for key in ("plain_prefill", "spec_prefill", "plain", "spec")}
                                for arm in ARMS} for p in tt} for stem, tt in (("S", ts), ("P", tp), ("Q", tq))}
    gains = None
    if not serr and not perr:
        gains = {p: {key: c.gain(ts, p, key, ROUNDS) for key in ("plain_prefill", "spec_prefill", "plain", "spec")} for p in PROMPTS}
        gains.update({p: {key: c.gain(tp, p, key, P_ROUNDS) for key in ("plain_prefill", "spec_prefill")} for p in LONG})
    res["gains"] = gains
    res["p1_gains"] = {p: c.gain(tq, p, "plain_prefill", P_ROUNDS) for p in Q_PROMPTS} if not qerr else None
    med = lambda p, key: gains[p][key]["median"] if gains[p][key]["median"] is not None else -1
    speed = bool(gains) and all(med(p, "plain_prefill") >= GAIN for p in ("l",) + LONG) \
        and all(med(p, "spec") >= DECODE_GAIN and med(p, "plain") >= DECODE_GAIN for p in PROMPTS) \
        and res["p1_gains"] is not None and all((res["p1_gains"][p]["median"] or -1) >= P1_GAIN for p in Q_PROMPTS)
    sts = pw4.text(os.path.join(q, "STATUS"))
    got = {}
    for n_, rc in RUN_RE.findall(sts):
        got.setdefault(n_, []).append(rc)
    want = run_names()
    runerr = ["run %s: %r" % (n_, got.get(n_)) for n_ in want if got.get(n_) != ["0"]]
    runerr += ["unexpected run line %s" % n_ for n_ in got if n_ not in want]
    if str(rcs) != "0":
        runerr.append("queue rcs %r" % rcs)
    res["peak_mib"] = dict(re.findall(r" ([MSPQ] [\w ]+?) rc=0 peak (\d+) MiB", sts))
    res["runs"] = {"want": len(want), "lines": sum(len(v) for v in got.values()), "ok": not runerr}
    res["errors"] = {"kernel": kerr, "txn": xerr, "regression": rerr, "mtp": merr, "speed_runs": serr, "long_runs": perr, "p1_runs": qerr, "runs": runerr}
    res["speed_pass"] = speed
    exact = not any(res["errors"].values())
    res["verdict"] = ("PASS" if speed else "NO_BENEFIT") if exact else "FAIL"
    return res


def main():
    args = sys.argv[1:]
    opt = {}
    for k in ("--q13", "--q13m", "--r8", "--pw05", "--q14c", "--q14d", "--rcs", "--out"):
        if k not in args:
            sys.exit("usage: q4_14e_check.py <queue dir> --q13 d --q13m d --r8 d --pw05 f --q14c d --q14d d --rcs n --out f")
        i = args.index(k)
        opt[k] = args[i + 1]
        del args[i:i + 2]
    res = check(args[0], opt["--q13"], opt["--q13m"], opt["--r8"], opt["--pw05"], opt["--q14c"], opt["--q14d"], opt["--rcs"])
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

#!/usr/bin/env python3
"""Q4-14c strict check: prefill launches sort the routed slots by expert (queue 2026-12-06q; contract docs/07_tasks.md,
Q4 row, Q4-14c).

One binary F (gemv.cu astral_moe_sort_slots / astral_gemv_nvfp4_sorted, Gemv::sort_slots / launch_sorted,
ASTRAL_MOE_SORT, on by default; GPU greedy and Q4-14b's grouping on). Reads the queue directory and writes one receipt
(tmp, fsync, rename); the last line printed is the verdict.
  K     F's selftest: no FAIL line; both q4_argmax_rows, all q4_14b_check.GROUPED_CASES astral_gemv_nvfp4_grouped and all
        SORTED_CASES astral_gemv_nvfp4_sorted cases PASS.
  X, R, M as in q4_14a_check (their prefills now take the sorted path): PW05's and R8's sha256, Q4-13M's C rounds.
  S     ROUNDS rounds per prompt of the arms off (ASTRAL_MOE_SORT=0) and on (unset), DFlash2 --n 192: greedy "gpu",
        moe_group true, moe_sort false / true, commit mode StateOnly, gemv_shared [8, 2048], plain and spec tokens and
        rounds as Q4-13's.
  P     P_ROUNDS rounds of both arms on the long prompts LONG (q4_14c_prompts.py; DFlash2 --n P_N): the same fields; per
        prompt every run's plain tokens are one list of P_N tokens and every spec equals its plain.
  Speed (C0): per prompt the median over the rounds of 1 - t(on) / t(off). The plain prefill (ms) of l and of each long
        prompt gains at least GAIN; the spec and the plain decode (ms per returned token) of a1 a2 a3 l at least
        DECODE_GAIN (not slower). Correct but not faster: NO_BENEFIT.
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
import q4_14b_check as b  # noqa: E402

PROMPTS = a.PROMPTS
LONG = ("e3_8k", "e3_12k")
N = a.N
P_N = 32
ROUNDS = 5
P_ROUNDS = 3
GAIN = 0.10
DECODE_GAIN = -0.01
SORTED_CASES = 12
ARMS = {"off": False, "on": True}
RUN_RE = re.compile(r" (K selftest|X [sl]|R p\d|M (?:a1|a2|a3|l)|S (?:a1|a2|a3|l) (?:off|on) r\d|P e3_(?:8k|12k) (?:off|on) r\d) rc=(\d+)")


def run_names():
    names = ["K selftest"] + ["X %s" % p for p in a.X_PROMPTS] + ["R %s" % p for p in pw4.R_PROMPTS] + ["M %s" % p for p in PROMPTS]
    names += ["S %s %s r%d" % (p, arm, k) for k in range(1, ROUNDS + 1) for p in PROMPTS for arm in ARMS]
    names += ["P %s %s r%d" % (p, arm, k) for k in range(1, P_ROUNDS + 1) for p in LONG for arm in ARMS]
    return names


def check_kernel(q):
    errs = b.check_kernel(q)
    st = pw4.text(os.path.join(q, "K_selftest.log"))
    n = len(re.findall(r"^PASS\s+astral_gemv_nvfp4_sorted\s", st, re.M))
    if n != SORTED_CASES:
        errs.append("selftest: %d astral_gemv_nvfp4_sorted PASS lines, want %d" % (n, SORTED_CASES))
    return errs


def field_errors(name, j, sort):
    errs = []
    if j.get("greedy") != "gpu" or j.get("moe_group") is not True or j.get("moe_sort") is not sort:
        errs.append("%s: greedy %r, moe_group %r, moe_sort %r, want gpu, True, %r" % (name, j.get("greedy"), j.get("moe_group"), j.get("moe_sort"), sort))
    if j.get("commit_mode") != "StateOnly" or j.get("gemv_shared") != a.SHARED:
        errs.append("%s: commit_mode %r, gemv_shared %r" % (name, j.get("commit_mode"), j.get("gemv_shared")))
    return errs


def timing(j, steps):
    pl, sp = j["plain"], j["spec"]
    return {"plain_prefill": pl.get("prefill_ms"), "spec_prefill": sp.get("prefill_ms"),
            "plain": pl["decode_ms"] / steps, "spec": sp["decode_ms"] / steps}


def check_s(q, q13):
    errs, t = [], {}
    for p in PROMPTS:
        t[p] = {arm: {} for arm in ARMS}
        try:
            want, want_rounds = a.q13_ref(q13, p)
        except (OSError, ValueError, KeyError, TypeError) as e:
            errs.append("Q4-13 S_%s: %s" % (p, e))
            continue
        for k in range(1, ROUNDS + 1):
            for arm, sort in ARMS.items():
                name = "S_%s_%s_r%d" % (p, arm, k)
                try:
                    j = pw4.jload(os.path.join(q, name + ".json"))
                except (OSError, ValueError) as e:
                    errs.append("%s: %s" % (name, e))
                    continue
                e = field_errors(name, j, sort)
                pl, sp = j.get("plain") or {}, j.get("spec") or {}
                if pl.get("tokens") != want or len(want) != N:
                    e.append("%s: plain tokens differ from Q4-13's" % name)
                if sp.get("tokens") != pl.get("tokens"):
                    e.append("%s: spec tokens differ from plain" % name)
                if pw4.rounds_of(sp) != want_rounds:
                    e.append("%s: rounds differ from Q4-13's" % name)
                if pl.get("steps") != N - 1:
                    e.append("%s: plain steps %r" % (name, pl.get("steps")))
                errs += e
                if not e:
                    t[p][arm][k] = timing(j, N - 1)
    return errs, t


def check_p(q):
    errs, t = [], {}
    for p in LONG:
        t[p] = {arm: {} for arm in ARMS}
        first = None
        for k in range(1, P_ROUNDS + 1):
            for arm, sort in ARMS.items():
                name = "P_%s_%s_r%d" % (p, arm, k)
                try:
                    j = pw4.jload(os.path.join(q, name + ".json"))
                except (OSError, ValueError) as e:
                    errs.append("%s: %s" % (name, e))
                    continue
                e = field_errors(name, j, sort)
                pl, sp = j.get("plain") or {}, j.get("spec") or {}
                toks = pl.get("tokens")
                if not isinstance(toks, list) or len(toks) != P_N:
                    e.append("%s: %r plain tokens, want %d" % (name, len(toks) if isinstance(toks, list) else toks, P_N))
                elif first is None:
                    first = toks
                elif toks != first:
                    e.append("%s: plain tokens differ from the prompt's other runs" % name)
                if sp.get("tokens") != toks:
                    e.append("%s: spec tokens differ from plain" % name)
                if pl.get("steps") != P_N - 1:
                    e.append("%s: plain steps %r" % (name, pl.get("steps")))
                errs += e
                if not e:
                    t[p][arm][k] = timing(j, P_N - 1)
    return errs, t


def gain(t, p, key, rounds):
    off, on = t[p]["off"], t[p]["on"]
    v = [1 - on[k][key] / off[k][key] for k in range(1, rounds + 1) if k in off and k in on and on[k][key] and off[k][key]]
    return {"per_round": v, "median": statistics.median(v) if len(v) == rounds else None}


def check(q, q13, q13m, r8, pw05, rcs):
    res = {"thresholds": {"gain": GAIN, "decode_gain": DECODE_GAIN, "rounds": ROUNDS, "p_rounds": P_ROUNDS, "p_n": P_N,
                          "sorted_cases": SORTED_CASES}}
    kerr = check_kernel(q)
    xerr, res["x_sha256"] = a.check_txn(q, pw05)
    rerr, res["r_sha256"] = a.check_regression(q, r8)
    merr = a.check_m(q, q13, q13m)
    serr, ts = check_s(q, q13)
    perr, tp = check_p(q)
    res["report"] = {p: {arm: {key: pw4.med([x[key] for x in tt[p][arm].values()]) for key in ("plain_prefill", "spec_prefill", "plain", "spec")}
                         for arm in ARMS} for tt in (ts, tp) for p in tt}
    gains = None
    if not serr and not perr:
        gains = {p: {key: gain(ts, p, key, ROUNDS) for key in ("plain_prefill", "spec_prefill", "plain", "spec")} for p in PROMPTS}
        gains.update({p: {key: gain(tp, p, key, P_ROUNDS) for key in ("plain_prefill", "spec_prefill")} for p in LONG})
    res["gains"] = gains
    med = lambda p, key: gains[p][key]["median"] if gains[p][key]["median"] is not None else -1
    speed = bool(gains) and all(med(p, "plain_prefill") >= GAIN for p in ("l",) + LONG) \
        and all(med(p, "spec") >= DECODE_GAIN and med(p, "plain") >= DECODE_GAIN for p in PROMPTS)
    sts = pw4.text(os.path.join(q, "STATUS"))
    got = {}
    for n, rc in RUN_RE.findall(sts):
        got.setdefault(n, []).append(rc)
    want = run_names()
    runerr = ["run %s: %r" % (n, got.get(n)) for n in want if got.get(n) != ["0"]]
    runerr += ["unexpected run line %s" % n for n in got if n not in want]
    if str(rcs) != "0":
        runerr.append("queue rcs %r" % rcs)
    res["peak_mib"] = dict(re.findall(r" ([MSP] [\w ]+?) rc=0 peak (\d+) MiB", sts))
    res["runs"] = {"want": len(want), "lines": sum(len(v) for v in got.values()), "ok": not runerr}
    res["errors"] = {"kernel": kerr, "txn": xerr, "regression": rerr, "mtp": merr, "speed_runs": serr, "long_runs": perr, "runs": runerr}
    res["speed_pass"] = speed
    exact = not any(res["errors"].values())
    res["verdict"] = ("PASS" if speed else "NO_BENEFIT") if exact else "FAIL"
    return res


def main():
    args = sys.argv[1:]
    opt = {}
    for k in ("--q13", "--q13m", "--r8", "--pw05", "--rcs", "--out"):
        if k not in args:
            sys.exit("usage: q4_14c_check.py <queue dir> --q13 d --q13m d --r8 d --pw05 f --rcs n --out f")
        i = args.index(k)
        opt[k] = args[i + 1]
        del args[i:i + 2]
    res = check(args[0], opt["--q13"], opt["--q13m"], opt["--r8"], opt["--pw05"], opt["--rcs"])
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

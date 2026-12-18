#!/usr/bin/env python3
"""Q4-14b strict check: verify launches share each routed expert's NVFP4 weight loads (queue 2026-12-06p; contract
docs/07_tasks.md, Q4 row, Q4-14b).

One binary F (gemv.cu astral_gemv_nvfp4_grouped, Gemv::launch_ids_grouped, ASTRAL_MOE_GROUP, on by default; with GPU
greedy). Reads the queue directory and writes one receipt (tmp, fsync, rename); the last line printed is the verdict.
  K     F's selftest: no FAIL line, both q4_argmax_rows cases and all GROUPED_CASES astral_gemv_nvfp4_grouped cases PASS.
  X     F's qwen4-txn (state-only, tail 64, q4_14a_check.X_ARMS) on s and l: every file PW05's receipt records for its X b
        runs has the same sha256.
  R     F's qwen4-gpu on p1..p3: R8's sha256.
  M     F's MTP runs (global, depths 1..5): as in q4_14a_check (tokens equal to plain and Q4-13's, rounds as Q4-13M's C).
  S     ROUNDS rounds per prompt of the arms off (ASTRAL_MOE_GROUP=0) and on (unset), DFlash2: greedy "gpu", moe_group
        false / true, commit mode StateOnly, gemv_shared [8, 2048], plain and spec tokens and rounds as Q4-13's. Speed
        (C0): per prompt, the median over the rounds of 1 - t(on) / t(off), t the spec decode ms per returned token, at
        least GAIN (2%: the change is C0 and Q4-14a's rounds varied by about 0.3%; the smoke gave about 2.6%); the same for the plain decode (one-token launches, unchanged) at least PLAIN_GAIN. Correct but not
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

PROMPTS = a.PROMPTS
N = a.N
ROUNDS = 5
GAIN = 0.02
PLAIN_GAIN = -0.01
GROUPED_CASES = 15
ARMS = {"off": False, "on": True}
RUN_RE = re.compile(r" (K selftest|X [sl]|R p\d|M (?:a1|a2|a3|l)|S (?:a1|a2|a3|l) (?:off|on) r\d) rc=(\d+)")


def run_names():
    names = ["K selftest"] + ["X %s" % p for p in a.X_PROMPTS] + ["R %s" % p for p in pw4.R_PROMPTS] + ["M %s" % p for p in PROMPTS]
    names += ["S %s %s r%d" % (p, arm, k) for k in range(1, ROUNDS + 1) for p in PROMPTS for arm in ARMS]
    return names


def check_kernel(q):
    errs = a.check_kernel(q)
    st = pw4.text(os.path.join(q, "K_selftest.log"))
    n = len(re.findall(r"^PASS\s+astral_gemv_nvfp4_grouped\s", st, re.M))
    if n != GROUPED_CASES:
        errs.append("selftest: %d astral_gemv_nvfp4_grouped PASS lines, want %d" % (n, GROUPED_CASES))
    return errs


def spec_errors(name, j, group, want, want_rounds):
    errs = []
    pl, sp = j.get("plain") or {}, j.get("spec") or {}
    if j.get("greedy") != "gpu" or j.get("moe_group") is not group:
        errs.append("%s: greedy %r, moe_group %r, want gpu, %r" % (name, j.get("greedy"), j.get("moe_group"), group))
    if j.get("commit_mode") != "StateOnly" or j.get("gemv_shared") != a.SHARED:
        errs.append("%s: commit_mode %r, gemv_shared %r" % (name, j.get("commit_mode"), j.get("gemv_shared")))
    if pl.get("tokens") != want or len(want) != N:
        errs.append("%s: plain tokens differ from Q4-13's" % name)
    if sp.get("tokens") != pl.get("tokens"):
        errs.append("%s: spec tokens differ from plain" % name)
    if pw4.rounds_of(sp) != want_rounds:
        errs.append("%s: rounds differ from Q4-13's" % name)
    steps = pl.get("steps")
    if steps != N - 1:
        errs.append("%s: plain steps %r" % (name, steps))
        steps = None
    return errs, steps


def check_s(q, q13):
    errs, t, rep = [], {}, {}
    for p in PROMPTS:
        t[p] = {arm: {"spec": {}, "plain": {}} for arm in ARMS}
        rep[p] = {arm: {"plain": [], "spec": [], "prefill": [], "draft": [], "verify": [], "commit": []} for arm in ARMS}
        try:
            want, want_rounds = a.q13_ref(q13, p)
        except (OSError, ValueError, KeyError, TypeError) as e:
            errs.append("Q4-13 S_%s: %s" % (p, e))
            continue
        for k in range(1, ROUNDS + 1):
            for arm, group in ARMS.items():
                name = "S_%s_%s_r%d" % (p, arm, k)
                try:
                    j = pw4.jload(os.path.join(q, name + ".json"))
                except (OSError, ValueError) as e:
                    errs.append("%s: %s" % (name, e))
                    continue
                e, steps = spec_errors(name, j, group, want, want_rounds)
                errs += e
                if e or steps is None:
                    continue
                pl, sp = j["plain"], j["spec"]
                t[p][arm]["spec"][k] = sp["decode_ms"] / steps
                t[p][arm]["plain"][k] = pl["decode_ms"] / steps
                r = rep[p][arm]
                r["spec"].append(t[p][arm]["spec"][k])
                r["plain"].append(t[p][arm]["plain"][k])
                r["prefill"].append(sp.get("prefill_ms"))
                for x in ("draft", "verify", "commit"):
                    v = [rd.get(x + "_ms") for rd in sp.get("rounds") or [] if isinstance(rd.get(x + "_ms"), (int, float))]
                    if v:
                        r[x].append(statistics.median(v))
    return errs, t, rep


def gains_of(t):
    out = {}
    for p in PROMPTS:
        g = {}
        for kind in ("spec", "plain"):
            off, on = t[p]["off"][kind], t[p]["on"][kind]
            v = [1 - on[k] / off[k] for k in range(1, ROUNDS + 1) if k in off and k in on]
            g[kind] = {"per_round": v, "median": statistics.median(v) if len(v) == ROUNDS else None}
        out[p] = g
    return out


def check(q, q13, q13m, r8, pw05, rcs):
    res = {"thresholds": {"gain": GAIN, "plain_gain": PLAIN_GAIN, "rounds": ROUNDS, "grouped_cases": GROUPED_CASES}}
    kerr = check_kernel(q)
    xerr, res["x_sha256"] = a.check_txn(q, pw05)
    rerr, res["r_sha256"] = a.check_regression(q, r8)
    merr = a.check_m(q, q13, q13m)
    serr, t, rep = check_s(q, q13)
    res["report"] = {p: {arm: {x: pw4.med(v) for x, v in r.items()} for arm, r in rep[p].items()} for p in rep}
    res["gains"] = gains = gains_of(t) if not serr else None
    med = lambda p, kind: gains[p][kind]["median"] if gains[p][kind]["median"] is not None else -1
    speed = bool(gains) and all(med(p, "spec") >= GAIN and med(p, "plain") >= PLAIN_GAIN for p in PROMPTS)
    sts = pw4.text(os.path.join(q, "STATUS"))
    got = {}
    for n, rc in RUN_RE.findall(sts):
        got.setdefault(n, []).append(rc)
    want = run_names()
    runerr = ["run %s: %r" % (n, got.get(n)) for n in want if got.get(n) != ["0"]]
    runerr += ["unexpected run line %s" % n for n in got if n not in want]
    if str(rcs) != "0":
        runerr.append("queue rcs %r" % rcs)
    res["peak_mib"] = dict(re.findall(r" ([MS] [\w ]+?) rc=0 peak (\d+) MiB", sts))
    res["runs"] = {"want": len(want), "lines": sum(len(v) for v in got.values()), "ok": not runerr}
    res["errors"] = {"kernel": kerr, "txn": xerr, "regression": rerr, "mtp": merr, "speed_runs": serr, "runs": runerr}
    res["speed_pass"] = speed
    exact = not any(res["errors"].values())
    res["verdict"] = ("PASS" if speed else "NO_BENEFIT") if exact else "FAIL"
    return res


def main():
    args = sys.argv[1:]
    opt = {}
    for k in ("--q13", "--q13m", "--r8", "--pw05", "--rcs", "--out"):
        if k not in args:
            sys.exit("usage: q4_14b_check.py <queue dir> --q13 d --q13m d --r8 d --pw05 f --rcs n --out f")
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

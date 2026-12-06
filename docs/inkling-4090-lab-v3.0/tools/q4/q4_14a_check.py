#!/usr/bin/env python3
"""Q4-14a strict check: the greedy choice on the GPU (queue 2026-12-06o; contract docs/07_tasks.md, Q4 row, Q4-14a).

NEW is the fork with Qwen4Ops::argmax_rows and Session::*_greedy (on by default); OLD is the current default binary
(state-only commit, the host picks from copied logits). Reads the queue directory and writes one receipt (tmp, fsync,
rename); the last line printed is the verdict.
  K     NEW's selftest: no FAIL line, both q4_argmax_rows cases PASS.
  X     NEW's qwen4-txn (state-only, tail 64, X_ARMS) on s and l: every file PW05's receipt records for its X b runs (the
        reference and each arm's rows) has the same sha256 (the logits path is unchanged).
  R     NEW's qwen4-gpu on p1..p3: R8's sha256 (logits, layers, stepwise, teacher layers).
  H     NEW with ASTRAL_GPU_GREEDY=0 (greedy "host"): plain and spec tokens and rounds as Q4-13's.
  M     NEW's MTP runs (greedy "gpu", global, depths 1..5): plain as Q4-13's; each depth's tokens equal to plain and its
        rounds as Q4-13M's C for (global, depth).
  S     ROUNDS rounds per prompt of OLD (no greedy field) and NEW (greedy "gpu"), DFlash2: commit mode StateOnly,
        gemv_shared [8, 2048], plain and spec tokens and rounds as Q4-13's. Speed (C0): per prompt, the median over the
        rounds of 1 - t(new) / t(old), t the spec decode ms per returned token, at least GAIN, and the same for the plain
        decode at least PLAIN_GAIN (no slower). Correct but not faster: NO_BENEFIT.
  runs  every expected STATUS line once, rc 0, and the queue's rcs 0.
"""
import json
import os
import re
import statistics
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lq_pw04_check as pw4  # noqa: E402

PROMPTS = pw4.PROMPTS
N = pw4.N
ROUNDS = 5
GAIN = 0.03
PLAIN_GAIN = 0.0
SHARED = [8, 2048]
DEPTHS = (1, 2, 3, 4, 5)
ARMS = {"old": None, "new": "gpu"}
X_PROMPTS = ("s", "l")
X_ARMS = "txn,gdn,ple,replay,overrun,hist"
RUN_RE = re.compile(r" (K selftest|X [sl]|R p\d|[HM] (?:a1|a2|a3|l)|S (?:a1|a2|a3|l) (?:old|new) r\d) rc=(\d+)")


def run_names():
    names = ["K selftest"] + ["X %s" % p for p in X_PROMPTS] + ["R %s" % p for p in pw4.R_PROMPTS]
    names += ["H %s" % p for p in PROMPTS] + ["M %s" % p for p in PROMPTS]
    names += ["S %s %s r%d" % (p, a, k) for k in range(1, ROUNDS + 1) for p in PROMPTS for a in ARMS]
    return names


def check_kernel(q):
    st = pw4.text(os.path.join(q, "K_selftest.log"))
    errs = ["selftest: FAIL lines"] if re.search(r"^FAIL", st, re.M) else []
    n = len(re.findall(r"^PASS\s+q4_argmax_rows\s", st, re.M))
    if n != 2:
        errs.append("selftest: %d q4_argmax_rows PASS lines, want 2" % n)
    return errs


def check_txn(q, pw05):
    errs, shas = [], {}
    try:
        want = pw4.jload(pw05)["transaction"]
    except (OSError, ValueError, KeyError, TypeError) as e:
        return ["PW05 receipt: %s" % e], shas
    for p in X_PROMPTS:
        ref = (want.get("b_%s" % p) or {}).get("sha256") or {}
        if not {"%s.txn.rows.f32" % p, "%s.ref.f32" % p} <= set(ref):
            errs.append("PW05 b_%s: sha256 of %r" % (p, sorted(ref)))
        for name, w in sorted(ref.items()):
            try:
                x = pw4.sha(os.path.join(q, "X", name))
            except OSError as e:
                errs.append("X %s: %s" % (name, e))
                continue
            shas[name] = x
            if x != w:
                errs.append("X %s: sha256 %s, PW05 %s" % (name, x[:16], str(w)[:16]))
    return errs, shas


def check_regression(q, r8):
    errs, shas = [], {}
    for p in pw4.R_PROMPTS:
        for f in pw4.R_FILES:
            a, b = os.path.join(q, "R_%s.%s" % (p, f)), os.path.join(r8, "%s.%s" % (p, f))
            try:
                x, y = pw4.sha(a), pw4.sha(b)
            except OSError as e:
                errs.append("R %s %s: %s" % (p, f, e))
                continue
            shas["%s.%s" % (p, f)] = x
            if x != y:
                errs.append("R %s %s: sha256 %s, R8 %s" % (p, f, x[:16], y[:16]))
    return errs, shas


def spec_errors(name, j, greedy, want, want_rounds):
    """The shared DFlash2 receipt checks; returns (errors, plain steps or None)."""
    errs = []
    pl, sp = j.get("plain") or {}, j.get("spec") or {}
    if j.get("greedy") != greedy:
        errs.append("%s: greedy %r, want %r" % (name, j.get("greedy"), greedy))
    if j.get("commit_mode") != "StateOnly" or j.get("gemv_shared") != SHARED:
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


def q13_ref(q13, p):
    ref = pw4.jload(os.path.join(q13, "S_%s.json" % p))
    return ref["plain"]["tokens"], pw4.rounds_of(ref["spec"])


def check_h(q, q13):
    errs = []
    for p in PROMPTS:
        name = "H_%s" % p
        try:
            want, want_rounds = q13_ref(q13, p)
            j = pw4.jload(os.path.join(q, name + ".json"))
        except (OSError, ValueError, KeyError, TypeError) as e:
            errs.append("%s: %s" % (name, e))
            continue
        errs += spec_errors(name, j, "host", want, want_rounds)[0]
    return errs


def check_m(q, q13, q13m):
    errs = []
    for p in PROMPTS:
        name = "M_%s" % p
        try:
            want, _ = q13_ref(q13, p)
            c = pw4.jload(os.path.join(q13m, "C_%s.json" % p))
            j = pw4.jload(os.path.join(q, name + ".json"))
        except (OSError, ValueError, KeyError, TypeError) as e:
            errs.append("%s: %s" % (name, e))
            continue
        cr = {(r.get("hnorm"), r.get("depth")): pw4.rounds_of(r) for r in c.get("spec_runs") or []}
        m = j.get("mtp") or {}
        if j.get("greedy") != "gpu" or j.get("commit_mode") != "StateOnly" or (m.get("depths"), m.get("hnorms")) != (list(DEPTHS), ["global"]):
            errs.append("%s: greedy %r, commit_mode %r, mtp %r" % (name, j.get("greedy"), j.get("commit_mode"), m))
        if (j.get("plain") or {}).get("tokens") != want:
            errs.append("%s: plain tokens differ from Q4-13's" % name)
        runs = j.get("spec_runs") or []
        if [(r.get("hnorm"), r.get("depth")) for r in runs] != [("global", d) for d in DEPTHS]:
            errs.append("%s: configurations %r" % (name, [(r.get("hnorm"), r.get("depth")) for r in runs]))
            continue
        for r in runs:
            d = r["depth"]
            if r.get("equal_to_plain") is not True or r.get("tokens") != want:
                errs.append("%s depth %d: tokens differ from plain" % (name, d))
            if pw4.rounds_of(r) != cr.get(("global", d)):
                errs.append("%s depth %d: rounds differ from Q4-13M's C" % (name, d))
    return errs


def check_s(q, q13):
    errs, t, rep = [], {}, {}
    for p in PROMPTS:
        t[p] = {a: {"spec": {}, "plain": {}} for a in ARMS}
        rep[p] = {a: {"plain": [], "spec": [], "prefill": [], "draft": [], "verify": [], "commit": []} for a in ARMS}
        try:
            want, want_rounds = q13_ref(q13, p)
        except (OSError, ValueError, KeyError, TypeError) as e:
            errs.append("Q4-13 S_%s: %s" % (p, e))
            continue
        for k in range(1, ROUNDS + 1):
            for a, greedy in ARMS.items():
                name = "S_%s_%s_r%d" % (p, a, k)
                try:
                    j = pw4.jload(os.path.join(q, name + ".json"))
                except (OSError, ValueError) as e:
                    errs.append("%s: %s" % (name, e))
                    continue
                e, steps = spec_errors(name, j, greedy, want, want_rounds)
                errs += e
                if e or steps is None:
                    continue
                pl, sp = j["plain"], j["spec"]
                t[p][a]["spec"][k] = sp["decode_ms"] / steps
                t[p][a]["plain"][k] = pl["decode_ms"] / steps
                r = rep[p][a]
                r["spec"].append(t[p][a]["spec"][k])
                r["plain"].append(t[p][a]["plain"][k])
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
            old, new = t[p]["old"][kind], t[p]["new"][kind]
            v = [1 - new[k] / old[k] for k in range(1, ROUNDS + 1) if k in old and k in new]
            g[kind] = {"per_round": v, "median": statistics.median(v) if len(v) == ROUNDS else None}
        out[p] = g
    return out


def check(q, q13, q13m, r8, pw05, rcs):
    res = {"thresholds": {"gain": GAIN, "plain_gain": PLAIN_GAIN, "rounds": ROUNDS}}
    kerr = check_kernel(q)
    xerr, res["x_sha256"] = check_txn(q, pw05)
    rerr, res["r_sha256"] = check_regression(q, r8)
    herr = check_h(q, q13)
    merr = check_m(q, q13, q13m)
    serr, t, rep = check_s(q, q13)
    res["report"] = {p: {a: {x: pw4.med(v) for x, v in r.items()} for a, r in rep[p].items()} for p in rep}
    res["gains"] = gains = gains_of(t) if not serr else None
    speed = bool(gains) and all((gains[p]["spec"]["median"] if gains[p]["spec"]["median"] is not None else -1) >= GAIN
                                and (gains[p]["plain"]["median"] if gains[p]["plain"]["median"] is not None else -1) >= PLAIN_GAIN for p in PROMPTS)
    sts = pw4.text(os.path.join(q, "STATUS"))
    lines = RUN_RE.findall(sts)
    got = {}
    for n, rc in lines:
        got.setdefault(n, []).append(rc)
    want = run_names()
    runerr = ["run %s: %r" % (n, got.get(n)) for n in want if got.get(n) != ["0"]]
    runerr += ["unexpected run line %s" % n for n in got if n not in want]
    if str(rcs) != "0":
        runerr.append("queue rcs %r" % rcs)
    res["peak_mib"] = dict(re.findall(r" ([HMS] [\w ]+?) rc=0 peak (\d+) MiB", sts))
    res["runs"] = {"want": len(want), "lines": len(lines), "ok": not runerr}
    res["errors"] = {"kernel": kerr, "txn": xerr, "regression": rerr, "host": herr, "mtp": merr, "speed_runs": serr, "runs": runerr}
    res["speed_pass"] = speed
    exact = not any(res["errors"].values())
    res["verdict"] = ("PASS" if speed else "NO_BENEFIT") if exact else "FAIL"
    return res


def main():
    a = sys.argv[1:]
    opt = {}
    for k in ("--q13", "--q13m", "--r8", "--pw05", "--rcs", "--out"):
        if k not in a:
            sys.exit("usage: q4_14a_check.py <queue dir> --q13 d --q13m d --r8 d --pw05 f --rcs n --out f")
        i = a.index(k)
        opt[k] = a[i + 1]
        del a[i:i + 2]
    res = check(a[0], opt["--q13"], opt["--q13m"], opt["--r8"], opt["--pw05"], opt["--rcs"])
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

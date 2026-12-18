#!/usr/bin/env python3
"""T58 summary: LoopCD-Hidden L0 / L1 and token-level early exit, against t58_contract.json.

usage: t58_sum.py <run dir> <contract json>

Reads <run>/a4.jsonl, a1.jsonl (ls-diag list output, one line per decode step), manifest.txt,
a4.off.jsonl (diagnosis-off control), a4.fresh.<name>.jsonl (fresh-session control) and STATUS.
Prints the statistics and the verdict lines (VALID / LOOPCD / EARLY_EXIT / T58).
"""
import json
import math
import os
import sys


def rows(path):
    if not os.path.exists(path):
        return []
    with open(path) as f:
        return [json.loads(l) for l in f if l.startswith("{")]


def manifest(path):
    out = []
    with open(path) as fh:
        for l in fh:
            f = l.split()
            if len(f) == 4:
                out.append((f[0], int(f[1]), int(f[2])))
    return out


def split_of(name):
    return "cal" if int(name.rsplit("_", 1)[1]) % 2 == 0 else "hold"


def exit_of(r, p, w):
    for e in r["ls"]["exits"]:
        if e["pass"] == p and abs(e["omega"] - w) < 1e-6:
            return e
    return None


def mean(v):
    return sum(v) / len(v) if v else float("nan")


def median(v):
    v = sorted(v)
    n = len(v)
    if not n:
        return float("nan")
    return v[n // 2] if n % 2 else 0.5 * (v[n // 2 - 1] + v[n // 2])


def quantiles(v, k):
    v = sorted(v)
    if not v:
        return []
    return sorted(set(v[min(len(v) - 1, int(i * len(v) / k))] for i in range(k)))


def check(steps, man, c):
    """Validity problems of one model's run (list of strings)."""
    bad = []
    by = {}
    for r in steps:
        by.setdefault(r["seq"], []).append(r)
    for name, _, gen in man:
        got = by.get(name, [])
        if len(got) != gen + 1:
            bad.append("%s: %d steps, want %d" % (name, len(got), gen + 1))
    omegas = [0.0] + list(c["omegas"])
    pick_bad = 0
    for r in steps:
        ls = r.get("ls")
        if not ls:
            bad.append("%s pos %s: no ls report" % (r["seq"], r["pos"]))
            continue
        need = [(1, 0.0)] + [(2, w) for w in omegas]
        if len(ls["exits"]) != c["exits_per_step"] or any(exit_of(r, p, w) is None for p, w in need):
            bad.append("%s pos %s: exits %s" % (r["seq"], r["pos"], [(e["pass"], e["omega"]) for e in ls["exits"]]))
        if not ls.get("l0"):
            bad.append("%s pos %s: no l0" % (r["seq"], r["pos"]))
        pick_bad += ls["final_pick"] != r["final"]
        pick_bad += sum(exit_of(r, p, 0.0) is not None and exit_of(r, p, 0.0)["pick"] != r["picks"][p - 1] for p in (1, 2))
    if steps and pick_bad > c["validity"]["final_pick_mismatch_max_frac"] * len(steps):
        bad.append("host / GPU pick mismatches: %d of %d steps" % (pick_bad, len(steps)))
    return bad[:20]


def agreement(steps, p, w):
    hit, kl = [], []
    for r in steps:
        e = exit_of(r, p, w)
        hit.append(e["pick"] == r["final"])
        kl.append(e["kl"])
    return (mean(hit), mean(kl), median(kl)) if steps else (float("nan"),) * 3


def loopcd(steps, c):
    lc = c["loopcd"]
    cal = [r for r in steps if split_of(r["seq"]) == "cal"]
    hold = [r for r in steps if split_of(r["seq"]) == "hold"]
    table = []
    for w in [0.0] + list(c["omegas"]):
        a_c, k_c, _ = agreement(cal, lc["exit_pass"], w)
        a_h, k_h, _ = agreement(hold, lc["exit_pass"], w)
        table.append((w, a_c, k_c, a_h, k_h))
    cand = [t for t in table if t[0] > 0]
    ok = [t for t in cand if t[2] <= lc["kl_mean_max"]]
    pool = ok or cand
    best = sorted(pool, key=lambda t: (-t[1], t[0]))[0]
    go = best[3] >= lc["agree_min"] and best[4] <= lc["kl_mean_max"]
    return table, best, go


def feats(steps):
    """Per step: (pass-1 margin, pass-1 pick wrong, pass-2 margin, pass-2 pick wrong, rel21 of all)."""
    out = []
    for r in steps:
        e1, e2 = exit_of(r, 1, 0.0), exit_of(r, 2, 0.0)
        out.append((e1["margin"], e1["pick"] != r["final"], e2["margin"], e2["pick"] != r["final"], r["ls"]["l0"]["all"]["rel21"]))
    return out


def decide(f, t1, t2, sg):
    if f[0] >= t1:
        return 1, f[1]
    if f[2] >= t2 and f[4] <= sg:
        return 2, f[3]
    return 3, False


def eval_policy(fs, t1, t2, sg):
    if not fs:
        return float("nan"), float("nan")
    mism, passes = 0, 0
    for f in fs:
        p, wrong = decide(f, t1, t2, sg)
        passes += p
        mism += wrong
    return mism / len(fs), passes / len(fs)


def fit_policy(fs, taus1, taus2, sigmas, mism_max):
    """Least mean passes with mismatch rate <= mism_max (ties to fewer mismatches), or None."""
    best = None
    for t1 in taus1:
        for t2 in taus2:
            for sg in sigmas:
                m, ps = eval_policy(fs, t1, t2, sg)
                if m <= mism_max and (best is None or (ps, m) < best[0]):
                    best = ((ps, m), (t1, t2, sg))
    return None if best is None else best[1]


def cost(fs, t1, t2, sg, cm):
    ms = []
    for f in fs:
        p, _ = decide(f, t1, t2, sg)
        ms.append(cm["ms_per_token_by_passes"][p - 1] + cm["exit_check_ms"] * min(p - 1, 2))
    return 1000.0 / mean(ms) if ms else float("nan")


def early_exit(steps, c):
    ee = c["early_exit"]
    cal = feats([r for r in steps if split_of(r["seq"]) == "cal"])
    hold = feats([r for r in steps if split_of(r["seq"]) == "hold"])
    inf = float("inf")
    taus1 = quantiles([f[0] for f in cal], ee["tau_quantiles"]) + [inf]
    taus2 = quantiles([f[2] for f in cal], ee["tau_quantiles"]) + [inf]
    sig = quantiles([f[4] for f in cal], ee["sigma_quantiles"]) + [inf]
    out = {}
    for name, sigmas in (("margin", [inf]), ("margin_rel21", sig)):
        th = fit_policy(cal, taus1, taus2, sigmas, ee["mismatch_max"])
        if th is None:
            out[name] = None
            continue
        m_c, p_c = eval_policy(cal, *th)
        m_h, p_h = eval_policy(hold, *th)
        out[name] = {"thresholds": th, "cal": (m_c, p_c), "hold": (m_h, p_h), "tok_s_hold": cost(hold, *th, c["cost_model"]),
                     "go": m_h <= ee["mismatch_max"] and p_h <= ee["mean_passes_max"]}
    return out


def l0_stats(steps):
    out = {}
    for part in ("all", "a", "cur"):
        cs = [r["ls"]["l0"][part]["cos21_32"] for r in steps]
        om = [r["ls"]["l0"][part]["omega_star"] for r in steps]
        rel = [r["ls"]["l0"][part]["rel21"] for r in steps]
        out[part] = {"cos_median": median(cs), "omega_median": median(om), "rel21_median": median(rel),
                     "frac_cos_neg": mean([x < 0 for x in cs])}
    return out


def controls(o, on_steps, c):
    bad = []
    off = rows(os.path.join(o, "a4.off.jsonl"))
    seqs = sorted({r["seq"] for r in off})
    if len(seqs) != c["validity"]["ctl_off_seqs"]:
        bad.append("diagnosis-off control: %d sequences" % len(seqs))
    for s in seqs:
        a = [r["final"] for r in off if r["seq"] == s]
        b = [r["final"] for r in on_steps if r["seq"] == s]
        if a != b:
            bad.append("diagnosis-off control: %s differs" % s)
    tol = c["validity"]["fresh_rel_tol"]
    nf = 0
    for f in sorted(os.listdir(o)):
        if not (f.startswith("a4.fresh.") and f.endswith(".jsonl")):
            continue
        nf += 1
        name = f[len("a4.fresh."):-len(".jsonl")]
        a = rows(os.path.join(o, f))
        b = [r for r in on_steps if r["seq"] == name]
        same = len(a) == len(b) and all(same_line(x, y, tol) for x, y in zip(a, b))
        if not same:
            bad.append("fresh-session control: %s differs" % name)
    if nf != c["validity"]["ctl_fresh_seqs"]:
        bad.append("fresh-session control: %d sequences" % nf)
    return bad


def close(x, y, tol):
    if isinstance(x, (int, float)) and isinstance(y, (int, float)) and not isinstance(x, bool):
        return x == y or abs(x - y) <= tol * max(abs(x), abs(y), 1e-30)
    if isinstance(x, dict) and isinstance(y, dict):
        return x.keys() == y.keys() and all(close(x[k], y[k], tol) for k in x)
    if isinstance(x, list) and isinstance(y, list):
        return len(x) == len(y) and all(close(a, b, tol) for a, b in zip(x, y))
    return x == y


def same_line(x, y, tol):
    return all(close(x.get(k), y.get(k), tol) for k in ("pos", "final", "picks", "next", "ls"))


def status_bad(o):
    bad = []
    p = os.path.join(o, "STATUS")
    text = open(p).read() if os.path.exists(p) else ""
    for l in text.splitlines():
        f = l.split()
        if len(f) >= 3 and f[2].startswith("rc=") and f[2] != "rc=0" and f[1] != "sum":
            bad.append(l.strip())
    return bad


def report(o, c):
    man = manifest(os.path.join(o, "manifest.txt"))
    runs = {m: rows(os.path.join(o, m + ".jsonl")) for m in ("a4", "a1")}
    bad = status_bad(o)
    for m, steps in runs.items():
        bad += ["%s: %s" % (m, b) for b in check(steps, man, c)]
    if not bad:
        bad += controls(o, runs["a4"], c)
    lines = []
    for m, steps in runs.items():
        if not steps or any(b.startswith(m + ":") for b in bad):
            continue
        lines.append("== %s: %d steps in %d sequences" % (m, len(steps), len({r["seq"] for r in steps})))
        for p, w in [(1, 0.0), (2, 0.0)] + [(2, w) for w in c["omegas"]]:
            a, k, k50 = agreement(steps, p, w)
            lines.append("  exit pass %d w %.1f: agree %.4f, KL mean %.4f, median %.4f" % (p, w, a, k, k50))
        for part, s in l0_stats(steps).items():
            lines.append("  L0 %-3s: median cos(d21, d32) %.3f, median w* %.3f, median |d21|/|x2| %.3f, cos < 0 in %.1f%%"
                         % (part, s["cos_median"], s["omega_median"], s["rel21_median"], 100 * s["frac_cos_neg"]))
        table, best, go = loopcd(steps, c)
        for w, a_c, k_c, a_h, k_h in table:
            lines.append("  LoopCD w %.1f: calibration agree %.4f KL %.4f; holdout agree %.4f KL %.4f" % (w, a_c, k_c, a_h, k_h))
        lines.append("  LoopCD choice w %.1f -> holdout agree %.4f, KL %.4f: %s" % (best[0], best[3], best[4], "GO" if go else "FAIL"))
        for name, r in early_exit(steps, c).items():
            if r is None:
                lines.append("  early exit %s: no threshold meets the mismatch limit on calibration" % name)
                continue
            lines.append("  early exit %s: thresholds %s; calibration mismatch %.4f passes %.3f; holdout mismatch %.4f passes %.3f; T32 cost model %.1f tok/s: %s"
                         % (name, ["%.3g" % t for t in r["thresholds"]], r["cal"][0], r["cal"][1], r["hold"][0], r["hold"][1], r["tok_s_hold"], "GO" if r["go"] else "HOLD"))
    verdict = {}
    if bad:
        lines += ["INVALID: " + b for b in bad]
        verdict["T58"] = "INVALID"
    else:
        a4 = runs["a4"]
        s = l0_stats(a4)["all"]
        pre = s["cos_median"] ** 2 >= c["l0"]["old_prefilter"]["cos2_min"] and s["omega_median"] >= c["l0"]["old_prefilter"]["omega_min"] and s["cos_median"] > 0
        _, _, go = loopcd(a4, c)
        ee = early_exit(a4, c)
        verdict["L0_PREFILTER"] = "PASS" if pre else "HOLD (not binding)"
        verdict["LOOPCD"] = "GO" if go else "FAIL"
        verdict["EARLY_EXIT"] = "GO" if any(r and r["go"] for r in ee.values()) else "HOLD"
        verdict["T58"] = "PASS (measurement valid)"
    for k, v in verdict.items():
        lines.append("%s: %s" % (k, v))
    return lines, verdict


def main():
    o, cpath = sys.argv[1], sys.argv[2]
    lines, _ = report(o, json.load(open(cpath)))
    print("\n".join(lines))


if __name__ == "__main__":
    main()

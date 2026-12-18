"""LQ-R03 verdict (v3.0.412 contract): t3 vs stock per suite, per-item means over the 3 reps, paired sign tests.
H1: t3 think tokens shorter on both suites, p < 0.05. H2: per suite, accuracy drop <= 3 points and accuracy W/L not significant (p >= 0.05).
usage: lq_r03_verdict.py <run dir>"""
import json, math, os, sys
from collections import defaultdict


def sign_p(w, l):
    n = w + l
    if n == 0:
        return 1.0
    k = min(w, l)
    return min(1.0, 2 * sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n)


def load(q, a):
    d = defaultdict(list)
    for r in map(json.loads, open(os.path.join(q, "roll_%s.jsonl" % a))):
        d[(r["suite"], r["id"])].append((r["rep"], bool(r["ok"]), r["think_tokens"], r.get("wall_ms", 0)))
    return d


q = sys.argv[1]
arms = {a: load(q, a) for a in ("stock", "lo", "t2", "t3")}
verdict = {}
for suite in ("agentic_state_planner", "humanevalfix_think"):
    print("==", suite)
    base = {k: v for k, v in arms["stock"].items() if k[0] == suite}
    for a in ("lo", "t2", "t3"):
        x = arms[a]
        keys = [k for k in base if k in x and len(x[k]) == len(base[k]) == 3]
        m = lambda v, i: sum(r[i] for r in v) / len(v)
        acc_b = sum(m(base[k], 1) for k in keys) / len(keys)
        acc_a = sum(m(x[k], 1) for k in keys) / len(keys)
        w = sum(m(x[k], 1) > m(base[k], 1) for k in keys); l = sum(m(x[k], 1) < m(base[k], 1) for k in keys)
        sh = sum(m(x[k], 2) < m(base[k], 2) for k in keys); lo_ = sum(m(x[k], 2) > m(base[k], 2) for k in keys)
        tb = sum(m(base[k], 2) for k in keys) / len(keys); ta = sum(m(x[k], 2) for k in keys) / len(keys)
        wb = sum(m(base[k], 3) for k in keys) / len(keys); wa = sum(m(x[k], 3) for k in keys) / len(keys)
        pa, pt = sign_p(w, l), sign_p(sh, lo_)
        print("  %-3s items %3d acc %.2f%% vs %.2f%% (W/L %d/%d p %.4f); think %.1f vs %.1f (%+.1f%%, shorter/longer %d/%d p %.3g); wall %.0f vs %.0f ms (%+.1f%%)"
              % (a, len(keys), 100 * acc_a, 100 * acc_b, w, l, pa, ta, tb, 100 * (ta / tb - 1), sh, lo_, pt, wa, wb, 100 * (wa / wb - 1)))
        if a == "t3":
            verdict[suite] = (len(keys) == len(base), ta < tb and pt < 0.05, (acc_b - acc_a) <= 0.03 and not (l > w and pa < 0.05))
complete = all(v[0] for v in verdict.values())
h1 = all(v[1] for v in verdict.values()); h2 = all(v[2] for v in verdict.values())
print("complete", complete, "H1", h1, "H2", h2, "->", "INCOMPLETE" if not complete else "PASS" if h1 and h2 else "PARTIAL" if h1 else "FAIL")

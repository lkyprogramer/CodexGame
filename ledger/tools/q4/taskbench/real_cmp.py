#!/usr/bin/env python3
"""Real tasks of a candidate against frozen runs: pass-rate difference and model time a solved task, 95 % from a bootstrap over tasks and attempts.
usage: real_cmp.py <base.jsonl> <cand.jsonl> [<label>]"""
import json, random, sys
D = {}
for a, f in zip("AB", sys.argv[1:3]):
    for l in open(f):
        r = json.loads(l)
        D.setdefault(r["task"], {}).setdefault(a, []).append(r)
assert all(set(v) == {"A", "B"} for v in D.values()), "a task is missing on one side"


def show(name, T, seed=29):
    tot = lambda P, k: sum(r[k] or 0 for v in P for r in v)
    pick = lambda ts, a, res: [([rnd.choice(D[t][a]) for _ in D[t][a]] if res else D[t][a]) for t in ts]
    rnd = random.Random(seed)
    o = []
    for a in "AB":
        P = pick(T, a, 0)
        n, ok = sum(map(len, P)), tot(P, "ok")
        o.append((ok, n, tot(P, "model_s") / ok, tot(P, "wall_s") / ok, tot(P, "out") / ok, tot(P, "out_think") / ok, tot(P, "out") / tot(P, "model_s")))
    for lab, res in (("tasks", 0), ("tasks+attempts", 1)):
        d, m = [], []
        for _ in range(5000):
            ts = [rnd.choice(T) for _ in T]
            A, B = pick(ts, "A", res), pick(ts, "B", res)
            d.append(100 * (tot(B, "ok") / sum(map(len, B)) - tot(A, "ok") / sum(map(len, A))))
            m.append(tot(B, "model_s") / max(1, tot(B, "ok")) / (tot(A, "model_s") / max(1, tot(A, "ok"))))
        d.sort(); m.sort()
        if not res:
            print(name, len(T), *("%s %d/%d model %.1f wall %.1f out %.0f think %.0f tok/s %.1f |" % ((x,) + y) for x, y in zip("AB", o)))
        print("   %-15s B-A %.1f pts [%.1f, %.1f]; model s a solved task %.3f [%.3f, %.3f]" % (lab, 100 * (o[1][0] / o[1][1] - o[0][0] / o[0][1]), d[125], d[4874], o[1][2] / o[0][2], m[125], m[4874]))


T = sorted(D)
show("all", T)
for n, c in (("A tier", "a"), ("java", "j"), ("code", "st"), ("c", "c")):
    show(n, [t for t in T if t[0] in c])
print("tasks that differ by 40 points or more:")
for t in T:
    a, b = D[t]["A"], D[t]["B"]
    x, y = sum(r["ok"] for r in a) / len(a), sum(r["ok"] for r in b) / len(b)
    if abs(x - y) >= .4:
        print("  %-28s %d/%d -> %d/%d" % (t, sum(r["ok"] for r in a), len(a), sum(r["ok"] for r in b), len(b)))
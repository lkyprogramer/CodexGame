#!/usr/bin/env python3
"""rules_mq.txt, parts 2-4: M against A on the 55 tasks. usage: mq_cmp.py <M merged,...> <new A merged,...>   (the 12 older passes of A are added here)"""
import json, os, random, sys
H = os.path.expanduser("~"); R = H + "/inkling-lab-v3/runs/q4/r28/merged/"
OLD = [R + "v2_A.jsonl", R + "v2_B.jsonl", H + "/taskbench/runs/r29_cand/merged.jsonl"]
def load(fs):
    d = {}
    for f in fs:
        for l in open(f):
            r = json.loads(l); d.setdefault(r["task"], []).append(r)
    return d
M, NEW = load(sys.argv[1].split(",")), load(sys.argv[2].split(",")); A = load(OLD + sys.argv[2].split(",")); T = sorted(M); rnd = random.Random(31)
assert len(T) == 55 and set(A) == set(NEW) == set(T)
for n, d in (("M", M), ("A new", NEW), ("A all", A)): assert len({len(v) for v in d.values()}) == 1, n + ": passes differ by task"
S = lambda P, k: sum(r[k] or 0 for v in P for r in v)
rate = lambda P: 100 * S(P, "ok") / sum(map(len, P))
def line(n, d):
    P = list(d.values()); ok = S(P, "ok"); dec = sum(S(P, k) for k in ("decode_think_s", "decode_text_s", "decode_args_s"))
    print("%-6s passes %2d: %d/%d %.1f%% | a solved task: model %.1f s, wall %.1f s, out %.0f, thinking %.0f | %.2f ms a decoded token, first tokens %.2f s a 1K new prompt | timeouts %d" % (n, len(P[0]), ok, sum(map(len, P)), rate(P),
          S(P, "model_s") / ok, S(P, "wall_s") / ok, S(P, "out") / ok, S(P, "out_think") / ok, 1e3 * dec / S(P, "out"), 1e3 * S(P, "ttft_sum_s") / S(P, "in_new"), S(P, "timeout")))
    return S(P, "model_s") / ok
mt = line("M", M); line("A new", NEW); line("A all", A)
def cmp(n, a, ts, tasks):
    d = []
    for _ in range(5000):
        t = [rnd.choice(ts) for _ in ts] if tasks else ts
        d.append(rate([[rnd.choice(M[x]) for _ in M[x]] for x in t]) - rate([[rnd.choice(a[x]) for _ in a[x]] for x in t]))
    d.sort(); e = rate([M[x] for x in ts]) - rate([a[x] for x in ts]); print("  %-28s M-A %+.1f points [%+.1f, %+.1f]%s" % (n, e, d[125], d[4874], " tasks resampled too" if tasks else "")); return e, d[125]
e, lo = cmp("all, 55, against all of A", A, T, False); cmp("all, 55, against all of A", A, T, True); cmp("all, 55, against new A", NEW, T, False)
for n, c in (("daily", "a"), ("java", "j"), ("code", "st"), ("c", "c")): cmp(n, A, [t for t in T if t[0] in c], False)
for n, d in (("M", M), ("A new", NEW)):
    p = {}
    for v in d.values():
        for i, r in enumerate(v): p[i] = p.get(i, 0) + (r["ok"] or 0)
    print("  %s by pass: %s" % (n, " ".join(map(str, p.values()))))
print("tasks that differ by 35 points or more (A all -> M):")
for t in T:
    x, y = [sum(r["ok"] or 0 for r in d[t]) / len(d[t]) for d in (A, M)]
    if abs(x - y) >= .35: print("  %-28s %.0f%% -> %.0f%%" % (t, 100 * x, 100 * y))
print("TASKS", "gain %+.1f, low %+.1f, model %.1f s:" % (e, lo, mt), "PROVEN" if e >= 3 and lo > 0 and mt <= 57.4 else "NOT PROVEN" if e > 0 else "NONE")
sys.exit(0 if e > 0 else 4)

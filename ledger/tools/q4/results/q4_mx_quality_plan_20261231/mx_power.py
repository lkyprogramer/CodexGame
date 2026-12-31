"""How small a difference in passed tasks can M against A show? From the finished passes of the present experts (A) and of the NVFP4 experts (N) only; no result of M is read."""
import json, random, sys
R = "/".join(__file__.split("/")[:-3]); H = R.rsplit("/", 1)[0]
F = {"v2_A": R + "/runs/q4/r28/merged/v2_A.jsonl", "v2_B": R + "/runs/q4/r28/merged/v2_B.jsonl", "cand": H + "/taskbench/runs/r29_cand/merged.jsonl", "N": H + "/taskbench/runs/r29_nv/merged5.jsonl"}
D = {}
for k, f in F.items():
    d = {}
    for l in open(f):
        r = json.loads(l); d.setdefault(r["task"], []).append(int(bool(r["ok"])))
    D[k] = d; n = sum(map(len, d.values())); ok = sum(map(sum, d.values())); print(k, len(d), "tasks", ok, "/", n, "%.1f%%" % (100 * ok / n))
T = sorted(D["N"]); A = {t: D["v2_A"][t] + D["v2_B"][t] + D["cand"][t] for t in T}
nA = sum(map(len, A.values())); print("A pooled %d/%d %.1f%%" % (sum(map(sum, A.values())), nA, 100 * sum(map(sum, A.values())) / nA))
print("tasks A always solves", sum(all(v) for v in A.values()), "| never", sum(not any(v) for v in A.values()), "| 95%% or more %d" % sum(sum(v) / len(v) >= .95 for v in A.values()))
pa = {t: (sum(A[t]) + .2) / (len(A[t]) + .4) for t in T}   # A: 12 passes, light smoothing
rnd = random.Random(31); miss = sum(1 - p for p in pa.values()) / len(T) * 100
def draw(p, n): return {t: sum(rnd.random() < p[t] for _ in range(n)) / n for t in T}
print("A fails %.1f points; a gain of g points = every task's failures cut by g / that" % miss)
for m in (5, 10, 15):
    for a in (12, 17, 22):
        out = []
        for g in (0, 2, 3, 4, 5.6):
            pm = {t: 1 - (1 - pa[t]) * (1 - g / miss) for t in T}; hit = ge3 = 0; S = []
            for _ in range(1500):
                x, y = draw(pa, a), draw(pm, m); e = 100 * sum(y[t] - x[t] for t in T) / len(T)
                v = sum(x[t] * (1 - x[t]) / (a - 1) + y[t] * (1 - y[t]) / (m - 1) for t in T) ** .5 / len(T) * 100
                S.append(e); hit += e - 1.96 * v > 0; ge3 += e >= 3
            mu = sum(S) / len(S); sd = (sum((z - mu) ** 2 for z in S) / len(S)) ** .5
            out.append("%.1f: %.0f%% / %.0f%%" % (g, hit / 15, ge3 / 15))
        print("M %2d A %2d: 95%% +-%.1f | true gain: interval above 0 / estimate >= 3 | " % (m, a, 1.96 * sd) + " | ".join(out))

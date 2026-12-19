#!/usr/bin/env python3
"""v3.0.483 G3: paired summary of the attempts. usage: g3_sum.py <out dir> [--think high] [--json]
Expected time = total wall of all attempts / successes (a failed attempt costs its time). Intervals: bootstrap over tasks, 10,000 draws, fixed seed."""
import json, os, random, sys
out = sys.argv[1]; think = sys.argv[sys.argv.index("--think") + 1] if "--think" in sys.argv else "high"
def rows(f): p = out + "/" + f; return [json.loads(l) for l in open(p)] if os.path.exists(p) else []
key = lambda r: (r["arm"], r["task"], r["think"], r["rep"])
g = {key(r): r for r in rows("grades.jsonl")}; R = {}
for r in rows("runs.jsonl"): R[key(r)] = {**r, "ok": g.get(key(r), {}).get("ok")}
skip = sys.argv[sys.argv.index("--without") + 1].split(",") if "--without" in sys.argv else []  # sensitivity only
R = [r for r in R.values() if r["think"] == think and r["task"] not in skip]; miss = [key(r) for r in R if r["ok"] is None]
by = {}
for r in R:
    if r["ok"] is not None: by.setdefault(r["task"], {}).setdefault(r["arm"], []).append(r)
arms = ("qwen", "glimmer"); both = sorted(t for t in by if all(a in by[t] for a in arms))
def stat(ts):
    s = {}
    for a in arms:
        n = sum(len(by[t][a]) for t in ts); k = sum(r["ok"] for t in ts for r in by[t][a]); w = sum(r["wall"] for t in ts for r in by[t][a]); s[a] = (n, k, w, w / k if k else float("inf"))
    rate = [sum(sum(r["ok"] for r in by[t][a]) / len(by[t][a]) for t in ts) / len(ts) for a in arms]
    q, m = s["qwen"], s["glimmer"]; return {"qwen": q, "glimmer": m, "diff": rate[1] - rate[0], "ratio": m[3] / q[3] if q[1] and m[1] else float("inf") if q[1] else float("nan"), "wall": (m[2] / m[0]) / (q[2] / q[0])}
def ci(ts, f, n=10000):
    rnd = random.Random(20261219); v = sorted(x for x in (stat([rnd.choice(ts) for _ in ts])[f] for _ in range(n)) if x == x); return v[int(.025 * len(v))], v[int(.975 * len(v)) - 1]
print("think=%s attempts=%d ungraded=%s" % (think, len(R), miss))
print("%-26s %-22s %s" % ("task", "qwen ok/n  mean s", "glimmer ok/n  mean s"))
for t in sorted(by): print("%-26s " % t + "   ".join("%d/%d %7.0f" % (sum(r["ok"] for r in by[t][a]), len(by[t][a]), sum(r["wall"] for r in by[t][a]) / len(by[t][a])) + ("T" if any(r["timeout"] for r in by[t][a]) else " ") if a in by[t] else "   -" for a in arms))
for a in arms:
    x = [r for t in by for r in by[t].get(a, [])]
    if x: k = sum(r["ok"] for r in x); w = sum(r["wall"] for r in x); print("%s: %d/%d = %.0f%%, wall %.0f s, mean %.0f s, expected time %.0f s, timeouts %d" % (a, k, len(x), 100 * k / len(x), w, w / len(x), w / k if k else -1, sum(r["timeout"] for r in x)))
if both:
    s = stat(both); print("paired on %d tasks: success %+.1f points [%.1f, %.1f]; expected time ratio %.2f [%.2f, %.2f]; plain wall ratio %.2f [%.2f, %.2f]" % ((len(both), 100 * s["diff"]) + tuple(100 * x for x in ci(both, "diff")) + (s["ratio"],) + ci(both, "ratio") + (s["wall"],) + ci(both, "wall")))

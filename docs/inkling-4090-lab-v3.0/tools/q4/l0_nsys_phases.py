"""L0 (v3.0.420): split an nsys trace of one qwen4-prof run into its phases.

usage: python3 -IB l0_nsys_phases.py <trace.sqlite> <qwen4-prof report.json> > phases.json
The device idles at least the gap (--gap-ms, at least 300) before each phase, so kernels separated by more than 100 ms of idle
start a new window; the last len(phases) windows are the phases in the report's order (weight loading launches kernels before
the first gap). Per phase: kernels, span, kernel time, and the 40 kernels with the most time (calls and mean us), per launch.
"""
import json
import sqlite3
import sys

db, rep = sys.argv[1], sys.argv[2]
phases = json.load(open(rep))["phases"]
c = sqlite3.connect(db)
k = c.execute(
    "select k.start, k.end, s.value || ' g' || k.gridX || 'x' || k.gridY || 'x' || k.gridZ || ' b' || k.blockX "
    "from CUPTI_ACTIVITY_KIND_KERNEL k join StringIds s on s.id = k.shortName order by k.start"
).fetchall()
wins, cur = [], [k[0]]
for x in k[1:]:
    if x[0] - cur[-1][1] > 100e6:
        wins.append(cur)
        cur = [x]
    else:
        cur.append(x)
wins.append(cur)
out = {"windows": len(wins), "phases": []}
for p, w in zip(phases, wins[-len(phases):]):
    n = max(int(p.get("launches", 1)), 1)
    busy = sum(e - s for s, e, _ in w)
    span = w[-1][1] - w[0][0]
    agg = {}
    for s, e, name in w:
        a = agg.setdefault(name, [0, 0])
        a[0] += e - s
        a[1] += 1
    top = sorted(agg.items(), key=lambda kv: -kv[1][0])[:40]
    out["phases"].append({
        "name": p["name"], "launches": n, "wall_ms": p["wall_ms"], "kernels_per_launch": len(w) / n,
        "span_ms_per_launch": span / 1e6 / n, "kernel_ms_per_launch": busy / 1e6 / n,
        "top": [{"kernel": name, "ms_per_launch": t / 1e6 / n, "calls_per_launch": cnt / n, "us_each": t / 1e3 / cnt} for name, (t, cnt) in top],
    })
json.dump(out, sys.stdout, indent=1)

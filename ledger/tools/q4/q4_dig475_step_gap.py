#!/usr/bin/env python3
"""v3.0.475: per plain step of qwen4-spec under nsys --cuda-graph-trace=graph (exported sqlite): the step period and the
GPU idle time between the step's 4-byte token copy back and the next GPU activity (the host round trip), with one example
boundary. Usage: python3 -I q4_dig475_step_gap.py <export.sqlite>"""
import sqlite3, sys, collections, statistics as st
db = sqlite3.connect(sys.argv[1])
names = dict(db.execute("select id, value from StringIds"))
mem = db.execute("select start, end, copyKind, bytes from CUPTI_ACTIVITY_KIND_MEMCPY order by start").fetchall()
ker = db.execute("select start, end, shortName from CUPTI_ACTIVITY_KIND_KERNEL order by start").fetchall()
ev = sorted([(s, e, "H2D%d" % b if k == 1 else "D2H%d" % b if k == 2 else "M%d" % k) for s, e, k, b in mem] + [(s, e, names.get(n, str(n))) for s, e, n in ker])
# find the longest run of the repeating per-step pattern: a small D2H followed later by H2D ... D2H
d2h = [x for x in ev if x[2].startswith("D2H") and int(x[2][3:]) <= 64]
print("small D2H", len(d2h), collections.Counter(x[2] for x in d2h).most_common(4))
# group consecutive small D2H with spacing 3-8 ms (plain steps)
runs, cur = [], [d2h[0]]
for x in d2h[1:]:
    if 2.5e6 < x[0] - cur[-1][0] < 9e6: cur.append(x)
    else:
        runs.append(cur); cur = [x]
runs.append(cur)
runs.sort(key=len, reverse=True)
r = runs[0]; print("longest run of steps", len(r))
a0, a1 = r[1][0], r[-2][1]
seg = [x for x in ev if a0 - 1 <= x[0] <= a1]
c = collections.Counter(x[2] for x in seg); print("events in run:", c.most_common(10))
period = [(r[i + 1][0] - r[i][0]) / 1e3 for i in range(1, len(r) - 2)]
# per step: after D2H end of step i, next GPU activity start (H2D of step i+1), and the argmax kernels before D2H
gaps, pre = [], []
for i in range(1, len(r) - 2):
    e_i = r[i][1]
    nxt = [x for x in seg if x[0] > e_i][:3]
    if nxt: gaps.append((nxt[0][0] - e_i) / 1e3)
    prev = [x for x in seg if x[1] <= r[i][0] and x[0] > r[i][0] - 300e3]
    pre.append(prev[-3:])
print("step period median %.1f us mean %.1f" % (st.median(period), sum(period) / len(period)))
print("idle after D2H until next GPU activity: median %.1f us p90 %.1f" % (st.median(gaps), sorted(gaps)[9 * len(gaps) // 10]))
i = len(r) // 2; e_i = r[i][1]
print("example around step boundary (us rel. to D2H end):")
for x in seg:
    if r[i][0] - 150e3 <= x[0] <= e_i + 150e3: print("  %+9.1f %+9.1f %s" % ((x[0] - e_i) / 1e3, (x[1] - e_i) / 1e3, x[2]))

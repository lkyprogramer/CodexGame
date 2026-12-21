#!/usr/bin/env python3
"""v3.0.489 S4 step 1: GPU idle inside the decode rounds of a lab server under nsys --cuda-graph-trace=graph (exported sqlite).
A round runs from one astral_q4_sample_cand launch to the next (one per verify, or per plain sampled step) when they are less
than 100 ms apart. Per round: period, GPU busy (union of kernels, graph executions, memcpys, memsets inside it) and idle; the
idle is also split by the activities on either side of each gap. Usage: python3 -I q4_s4_gaps.py <export.sqlite>"""
import collections, sqlite3, statistics as st, sys
db = sqlite3.connect(sys.argv[1])
tabs = {r[0] for r in db.execute("select name from sqlite_master where type='table'")}
names = dict(db.execute("select id, value from StringIds"))
ev = []
for s, e, n in db.execute("select start, end, shortName from CUPTI_ACTIVITY_KIND_KERNEL"):
    ev.append((s, e, names.get(n, str(n))))
for s, e, k, b in db.execute("select start, end, copyKind, bytes from CUPTI_ACTIVITY_KIND_MEMCPY"):
    ev.append((s, e, ("H2D" if k == 1 else "D2H" if k == 2 else "D2D" if k == 8 else "M%d" % k) + ("s" if b <= 4096 else "L")))
if "CUPTI_ACTIVITY_KIND_MEMSET" in tabs:
    for s, e in db.execute("select start, end from CUPTI_ACTIVITY_KIND_MEMSET"):
        ev.append((s, e, "memset"))
gt = [t for t in tabs if "GRAPH_TRACE" in t]
for t in gt:
    for s, e in db.execute("select start, end from %s" % t):
        ev.append((s, e, "graph"))
ev.sort()
print("tables with graph traces:", gt, "events:", len(ev))
sc = [x[0] for x in ev if "sample_cand" in x[2]]
print("sample_cand launches:", len(sc))
def cls(n):
    if n == "graph": return "graph"
    if n.startswith(("H2D", "D2H", "D2D", "memset", "M")): return n
    if "sample_cand" in n: return "sample_cand"
    return "k:" + n[:32]
rounds, idle_by = [], collections.Counter()
j = 0
for a, b in zip(sc, sc[1:]):
    if b - a > 100e6:
        continue
    while j < len(ev) and ev[j][1] <= a:
        j += 1
    k, busy, cur_s, cur_e, prev = j, 0, None, None, None
    gaps = []
    while k < len(ev) and ev[k][0] < b:
        s, e, n = ev[k]
        s, e = max(s, a), min(e, b)
        c = cls(n)
        if cur_e is None:
            cur_s, cur_e, prev = s, e, c
        elif s > cur_e:
            busy += cur_e - cur_s
            gaps.append((s - cur_e, prev, c))
            cur_s, cur_e, prev = s, e, c
        elif e >= cur_e:
            cur_e, prev = e, c
        k += 1
    if cur_e is not None:
        busy += cur_e - cur_s
    for gp, p, q in gaps:
        idle_by[(p, q)] += gp
    rounds.append((b - a, busy))
n = len(rounds)
per = [r[0] / 1e3 for r in rounds]; bz = [r[1] / 1e3 for r in rounds]; idl = [p - q for p, q in zip(per, bz)]
print("rounds %d  period mean %.1f us median %.1f  busy mean %.1f  idle mean %.1f median %.1f p90 %.1f" % (n, st.mean(per), st.median(per), st.mean(bz), st.mean(idl), st.median(idl), sorted(idl)[9 * n // 10]))
tot = sum(idle_by.values())
print("idle by (before -> after), us per round (share of idle):")
for (p, q), v in idle_by.most_common(20):
    print("  %7.1f  %5.1f%%  %s -> %s" % (v / 1e3 / n, 100 * v / tot, p, q))

#!/usr/bin/env python3
"""L3 step 1 (v3.0.452): how much of a decode step is device idle between dependent kernels, from an nsys sqlite export
(nsys profile --trace=cuda --cuda-graph-trace=node), i.e. the most a persistent decode kernel could take back by removing
kernel boundaries. Steps as in l1_nsys_steps.py (end at the widest LM head launch, first two dropped). Per step:
- busy_all: union of all kernel intervals; busy_compute: the same without the L2 prefetch kernels (astral_q4_read_ahead),
  which run beside the compute on their own streams and are not on the dependency chain;
- the idle intervals of the compute union (count, sum, histogram by length): every one is a point where no compute kernel ran;
- the main stream's kernel-to-kernel gaps (histogram).
Node tracing adds host-side cost per graph node, so the idle sums here are an upper bound; the caller pairs them with the
wall time of the same phase measured without nsys.
usage: l3_crit.py <sqlite> <json out>"""
import collections
import json
import sqlite3
import sys

EXCL = ("astral_q4_read_ahead",)
BINS = [1, 2, 4, 8, 16, 64, 1e18]
db = sqlite3.connect(sys.argv[1])
rows = db.execute(
    "SELECT s.value, k.start, k.end, k.gridX, k.streamId FROM CUPTI_ACTIVITY_KIND_KERNEL k "
    "JOIN StringIds s ON k.shortName = s.id ORDER BY k.start").fetchall()
heads = [r for r in rows if r[0].startswith("astral_gemv_q8_0")]
gmax = max(r[3] for r in heads)
heads = [r for r in heads if r[3] == gmax]
main = heads[0][4]
steps, prev_end = [], None
for h in heads:
    lo = prev_end if prev_end is not None else -1
    ks = [r for r in rows if lo < r[1] <= h[2]]
    if prev_end is not None:
        steps.append(ks)
    prev_end = h[2]
steps = steps[2:]
if not steps:
    sys.exit("no steps")


def merge(iv):
    out = []
    for s, e in sorted(iv):
        if out and s <= out[-1][1]:
            out[-1][1] = max(out[-1][1], e)
        else:
            out.append([s, e])
    return out


def hist(gaps):
    h = collections.OrderedDict()
    lo = 0
    for b in BINS:
        sel = [g for g in gaps if lo <= g < b]
        h["%g-%s" % (lo, "inf" if b > 1e17 else "%g" % b)] = [len(sel), round(sum(sel), 2)]
        lo = b
    return h


acc = collections.defaultdict(float)
idle_gaps, main_gaps = [], []
for ks in steps:
    first = min(r[1] for r in ks)
    last = max(r[2] for r in ks)
    acc["span"] += (last - first) / 1e3
    ua = merge([(r[1], r[2]) for r in ks])
    acc["busy_all"] += sum(e - s for s, e in ua) / 1e3
    comp = [r for r in ks if not r[0].startswith(EXCL)]
    uc = merge([(r[1], r[2]) for r in comp])
    acc["busy_compute"] += sum(e - s for s, e in uc) / 1e3
    acc["kernels"] += len(ks)
    acc["compute_kernels"] += len(comp)
    g = [(b[0] - a[1]) / 1e3 for a, b in zip(uc, uc[1:])]
    idle_gaps += g
    acc["compute_idle_intervals"] += len(g)
    mk = sorted((r[1], r[2]) for r in ks if r[4] == main)
    acc["main_kernels"] += len(mk)
    main_gaps += [max(0.0, (b[0] - a[1]) / 1e3) for a, b in zip(mk, mk[1:])]
n = len(steps)
out = {k: round(v / n, 2) for k, v in acc.items()}
out["steps"] = n
out["compute_idle"] = round(out["span"] - out["busy_compute"], 2)
out["compute_idle_hist_per_step"] = {k: [round(c / n, 2), round(s / n, 2)] for k, (c, s) in hist(idle_gaps).items()}
out["main_gap_hist_per_step"] = {k: [round(c / n, 2), round(s / n, 2)] for k, (c, s) in hist(main_gaps).items()}
json.dump(out, open(sys.argv[2], "w"), indent=1)
print(json.dumps(out))

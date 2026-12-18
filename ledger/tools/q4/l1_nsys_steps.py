#!/usr/bin/env python3
"""L1 (v3.0.426): the real per-step kernel timeline of one qwen4-prof phase from an nsys sqlite export (nsys profile
--trace=cuda --cuda-graph-trace=node --capture-range=cudaProfilerApi). Steps end at the LM head (the widest launch of an
astral_gemv_q8_0* kernel); the first two steps are dropped. Per step: the in-graph span (first kernel start to the LM head
end), the union of kernel intervals (busy) and the idle rest, the gap to the next step, per stream the kernel time; per
kernel (name, grid, stream) the launches per step and the mean duration. The main stream is the LM head's.
usage: l1_nsys_steps.py <sqlite> <json out>"""
import collections
import json
import sqlite3
import sys

db = sqlite3.connect(sys.argv[1])
rows = db.execute(
    "SELECT s.value, k.start, k.end, k.gridX, k.gridY, k.gridZ, k.blockX, k.streamId FROM CUPTI_ACTIVITY_KIND_KERNEL k "
    "JOIN StringIds s ON k.shortName = s.id ORDER BY k.start").fetchall()
heads = [r for r in rows if r[0].startswith("astral_gemv_q8_0")]
gmax = max(r[3] for r in heads)
heads = [r for r in heads if r[3] == gmax]
main = heads[0][7]
steps = []
prev_end = None
for h in heads:
    lo = prev_end if prev_end is not None else -1
    ks = [r for r in rows if lo < r[1] <= h[2]]
    if prev_end is not None:
        steps.append(ks)
    prev_end = h[2]
steps = steps[2:]
if not steps:
    sys.exit("no steps")


def union(iv):
    iv = sorted(iv)
    tot, cs, ce = 0, None, None
    for s, e in iv:
        if cs is None or s > ce:
            if cs is not None:
                tot += ce - cs
            cs, ce = s, e
        else:
            ce = max(ce, e)
    if cs is not None:
        tot += ce - cs
    return tot


per = []
for i, ks in enumerate(steps):
    first = min(r[1] for r in ks)
    last = max(r[2] for r in ks)
    span = last - first
    busy = union([(r[1], r[2]) for r in ks])
    mk = [r for r in ks if r[7] == main]
    mspan = max(r[2] for r in mk) - min(r[1] for r in mk)
    mbusy = union([(r[1], r[2]) for r in mk])
    bys = collections.Counter()
    for r in ks:
        bys[r[7]] += r[2] - r[1]
    per.append({"span": span, "busy": busy, "main_span": mspan, "main_busy": mbusy, "kernels": len(ks), "main_kernels": len(mk),
                "streams": dict(bys)})
n = len(per)
avg = lambda k: sum(p[k] for p in per) / n / 1e3
gaps = []
for a, b in zip(steps, steps[1:]):
    gaps.append(min(r[1] for r in b) - max(r[2] for r in a))
streams = collections.Counter()
for p in per:
    for s, t in p["streams"].items():
        streams[s] += t
agg = collections.defaultdict(lambda: [0, 0])
for ks in steps:
    for r in ks:
        key = (r[0], "(%d,%d,%d)" % (r[3], r[4], r[5]), r[6], "main" if r[7] == main else "s%d" % r[7])
        agg[key][0] += 1
        agg[key][1] += r[2] - r[1]
table = [{"kernel": k[0], "grid": k[1], "block": k[2], "stream": k[3], "per_step": c / n, "mean_us": t / c / 1e3, "us_per_step": t / n / 1e3}
         for k, (c, t) in sorted(agg.items(), key=lambda x: -x[1][1])]
out = {"steps": n, "span_us": avg("span"), "busy_us": avg("busy"), "idle_us": avg("span") - avg("busy"), "main_span_us": avg("main_span"),
       "main_busy_us": avg("main_busy"), "main_idle_us": avg("main_span") - avg("main_busy"), "kernels_per_step": avg("kernels") * 1e3,
       "main_kernels_per_step": avg("main_kernels") * 1e3, "gap_to_next_us": (sum(gaps) / len(gaps) / 1e3) if gaps else None,
       "stream_us_per_step": {("main" if s == main else "s%d" % s): t / n / 1e3 for s, t in streams.most_common()}, "kernels": table}
json.dump(out, open(sys.argv[2], "w"), indent=1)
print("steps %d: span %.1f us, busy %.1f (idle %.1f); main stream span %.1f busy %.1f (idle %.1f), %.0f of %.0f kernels; gap to next %s us" % (
    n, out["span_us"], out["busy_us"], out["idle_us"], out["main_span_us"], out["main_busy_us"], out["main_idle_us"],
    out["main_kernels_per_step"], out["kernels_per_step"], "%.1f" % out["gap_to_next_us"] if gaps else "-"))
print("streams: " + ", ".join("%s %.1f us" % kv for kv in out["stream_us_per_step"].items()))
for t in table[:40]:
    print("%7.1f us/step %5.1f x %7.2f us  %s %s %d %s" % (t["us_per_step"], t["per_step"], t["mean_us"], t["kernel"], t["grid"], t["block"], t["stream"]))

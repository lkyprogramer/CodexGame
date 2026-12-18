#!/usr/bin/env python3
"""L1 (v3.0.427): the kernel time of one qwen4-prof prefill or append phase from an nsys sqlite export (nsys profile --trace=cuda
--capture-range=cudaProfilerApi). Chunks start at each launch of the phase's first kernel (the embedding). Reports the span, the
union of kernel intervals (busy), per kernel (name, block) the launches and total ms, the kernel time per chunk for the first and
last chunks, and per kernel the share of the last quarter of the chunks (context-dependent work grows there).
usage: l1_nsys_prefill.py <sqlite> <json out>"""
import collections
import json
import sqlite3
import sys

db = sqlite3.connect(sys.argv[1])
rows = db.execute(
    "SELECT s.value, k.start, k.end, k.gridX, k.gridY, k.gridZ, k.blockX, k.streamId FROM CUPTI_ACTIVITY_KIND_KERNEL k "
    "JOIN StringIds s ON k.shortName = s.id ORDER BY k.start").fetchall()
if not rows:
    sys.exit("no kernels")
marker = rows[0][0]
starts = [i for i, r in enumerate(rows) if r[0] == marker]
chunks = [rows[a:b] for a, b in zip(starts, starts[1:] + [len(rows)])]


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


span = rows[-1][2] - rows[0][1]
busy = union([(r[1], r[2]) for r in rows])
agg = collections.defaultdict(lambda: [0, 0, 0])  # launches, ns, ns in the last quarter of chunks
q = max(1, len(chunks) * 3 // 4)
for ci, ch in enumerate(chunks):
    for r in ch:
        key = (r[0], r[6])
        agg[key][0] += 1
        agg[key][1] += r[2] - r[1]
        if ci >= q:
            agg[key][2] += r[2] - r[1]
per_chunk = [{"kernels": len(ch), "kernel_ms": sum(r[2] - r[1] for r in ch) / 1e6, "span_ms": (ch[-1][2] - ch[0][1]) / 1e6,
              "busy_ms": union([(r[1], r[2]) for r in ch]) / 1e6} for ch in chunks]
table = [{"kernel": k[0], "block": k[1], "launches": v[0], "ms": v[1] / 1e6, "last_quarter_ms": v[2] / 1e6}
         for k, v in sorted(agg.items(), key=lambda x: -x[1][1])]
out = {"marker": marker, "chunks": len(chunks), "kernels": len(rows), "span_ms": span / 1e6, "busy_ms": busy / 1e6,
       "kernel_ms": sum(r[2] - r[1] for r in rows) / 1e6, "per_chunk": per_chunk, "table": table}
json.dump(out, open(sys.argv[2], "w"), indent=1)
print("%d chunks (marker %s), %d kernels: span %.1f ms, busy %.1f ms, kernel sum %.1f ms" % (
    len(chunks), marker, len(rows), out["span_ms"], out["busy_ms"], out["kernel_ms"]))
for i in sorted({0, 1, len(chunks) // 2, len(chunks) - 2, len(chunks) - 1}):
    if 0 <= i < len(chunks):
        c = per_chunk[i]
        print("chunk %d: %d kernels, kernel %.1f ms, busy %.1f ms, span %.1f ms" % (i, c["kernels"], c["kernel_ms"], c["busy_ms"], c["span_ms"]))
for t in table[:45]:
    print("%9.1f ms %6d x  last quarter %8.1f ms  %s %d" % (t["ms"], t["launches"], t["last_quarter_ms"], t["kernel"], t["block"]))

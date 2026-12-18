#!/usr/bin/env python3
"""v3.0.474: critical-path attribution of one qwen4-prof phase from an nsys sqlite export (--trace=cuda
--cuda-graph-trace=node --capture-range=cudaProfilerApi). Steps as l1_nsys_steps.py (end at the widest astral_gemv_q8_0*
launch, first two dropped). Within each step, every gap of the main stream (the LM head's) between two of its kernels is
attributed to the kernel of another stream that ended last inside the gap (the one main waited on), or, when none did, to
"launch gap". Node tracing adds overhead to every launch, so absolute gaps are inflated; the ordering is not.
usage: q4_nsys_critical.py <sqlite> [<sqlite> ...]  -> JSON on stdout"""
import collections, json, sqlite3, sys
out = {}
for path in sys.argv[1:]:
    db = sqlite3.connect(path)
    rows = db.execute("SELECT s.value, k.start, k.end, k.gridX, k.streamId FROM CUPTI_ACTIVITY_KIND_KERNEL k "
                      "JOIN StringIds s ON k.shortName = s.id ORDER BY k.start").fetchall()
    heads = [r for r in rows if r[0].startswith("astral_gemv_q8_0")]
    gmax = max(r[3] for r in heads); heads = [r for r in heads if r[3] == gmax]; main = heads[0][4]
    steps, prev = [], None
    for h in heads:
        lo = prev if prev is not None else -1
        ks = [r for r in rows if lo < r[1] <= h[2]]
        if prev is not None: steps.append(ks)
        prev = h[2]
    steps = steps[2:]
    wait = collections.Counter(); mainbusy = collections.Counter(); ngap = 0; gaptot = 0; launch = 0; nlaunch = 0; span = 0
    for ks in steps:
        mk = [r for r in ks if r[4] == main]; ot = [r for r in ks if r[4] != main]
        span += max(r[2] for r in mk) - min(r[1] for r in mk)
        for r in mk: mainbusy[r[0]] += r[2] - r[1]
        for a, b in zip(mk, mk[1:]):
            g = b[1] - a[2]
            if g <= 0: continue
            ngap += 1; gaptot += g
            cand = [r for r in ot if a[2] < r[2] <= b[1]]
            if cand:
                w = max(cand, key=lambda r: r[2])
                wait[w[0] + " s%d" % w[4]] += w[2] - a[2] if w[2] - a[2] < g else g
                launch += max(0, b[1] - w[2]); nlaunch += 1 if b[1] > w[2] else 0
            else:
                launch += g; nlaunch += 1
    n = len(steps)
    out[path.split("/")[-1]] = {"steps": n, "main_span_us": round(span / n / 1e3, 1), "main_busy_us": round(sum(mainbusy.values()) / n / 1e3, 1),
        "main_gap_us": round(gaptot / n / 1e3, 1), "gaps_per_step": round(ngap / n, 1), "launch_gap_us": round(launch / n / 1e3, 1),
        "launch_gaps_per_step": round(nlaunch / n, 1),
        "waited_on_us": [(k, round(v / n / 1e3, 1)) for k, v in wait.most_common(15)],
        "main_top_us": [(k, round(v / n / 1e3, 1)) for k, v in mainbusy.most_common(20)]}
print(json.dumps(out, indent=1))

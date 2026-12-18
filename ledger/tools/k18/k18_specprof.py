#!/usr/bin/env python3
"""K18: GPU time of the attention in DSpark / DFlash2 verify passes, from an nsys sqlite export of
spec-generate. Kernels are grouped by (name, gridZ): verify passes launch the split attention with
gridZ = rows (k + 1), plain decode with gridZ = 1. A verify pass has one astral_ink_attn_split*
launch per slot (48). usage: k18_specprof.py <sqlite> [slots, default 48]"""
import sqlite3, sys, collections
db = sqlite3.connect(sys.argv[1])
slots = int(sys.argv[2]) if len(sys.argv) > 2 else 48
rows = db.execute("SELECT s.value, k.start, k.end, k.gridZ FROM CUPTI_ACTIVITY_KIND_KERNEL k JOIN StringIds s ON k.shortName = s.id").fetchall()
agg = collections.defaultdict(lambda: [0, 0])
for n, s, e, gz in rows:
    agg[(n, gz)][0] += 1
    agg[(n, gz)][1] += e - s
att = {k: v for k, v in agg.items() if k[0].startswith("astral_ink_attn_split")}
for z in sorted({k[1] for k in att}):
    n = sum(v[0] for k, v in att.items() if k[1] == z)
    t = sum(v[1] for k, v in att.items() if k[1] == z)
    passes = n / slots
    print("gridZ %d: %d split launches = %.1f passes, %.3f ms in all, %.3f ms per pass" % (z, n, passes, t / 1e6, t / 1e6 / max(passes, 1e-9)))
    for (name, zz), (c, tt) in sorted(att.items(), key=lambda x: -x[1][1]):
        if zz == z:
            print("   %-36s %6d launches  %9.3f ms  %8.1f us each" % (name, c, tt / 1e6, tt / c / 1e3))
tot = sum(v[1] for v in agg.values())
print("all kernels %.3f ms; top 12 by time:" % (tot / 1e6))
for (name, z), (c, t) in sorted(agg.items(), key=lambda x: -x[1][1])[:12]:
    print("   %-36s z=%d %6d launches %9.3f ms" % (name, z, c, t / 1e6))

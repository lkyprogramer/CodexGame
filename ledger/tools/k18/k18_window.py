#!/usr/bin/env python3
"""K18: GPU busy time vs wall time of each decode phase in an nsys sqlite export of spec-generate
(k18_specprof.sh keeps the .nsys-rep; export with nsys export --type sqlite). Prefills are the
bursts of astral_ink_attn_prefill* launches; each phase after a prefill (spec run 0, spec run 1,
plain) is reported up to the next prefill: wall time from its first kernel start to its last
kernel end, the summed kernel time, the split-attention part, and the kernel count.
usage: k18_window.py <sqlite>"""
import sqlite3, sys
db = sqlite3.connect(sys.argv[1])
rows = db.execute("SELECT k.start, k.end, s.value FROM CUPTI_ACTIVITY_KIND_KERNEL k JOIN StringIds s ON k.shortName = s.id ORDER BY k.start").fetchall()
pre = [i for i, r in enumerate(rows) if r[2].startswith("astral_ink_attn_prefill")]
bursts = []
for i in pre:
    if bursts and rows[i][0] - rows[bursts[-1][1]][1] < 3e8:   # within a prefill: tens of ms
        bursts[-1][1] = i
    else:
        bursts.append([i, i])
for b, (s, e) in enumerate(bursts):
    lo = e + 1
    # the phase ends where the next prefill burst's layer loop starts (its first kernel is a GEMM:
    # cut at the last kernel ending before a 50 ms gap or the next burst's first prefill kernel)
    hi = bursts[b + 1][0] if b + 1 < len(bursts) else len(rows)
    ph = rows[lo:hi]
    # drop the next prefill's leading kernels: stop at the first gap longer than 0.5 s
    for j in range(1, len(ph)):
        if ph[j][0] - ph[j - 1][1] > 5e8:
            ph = ph[:j]
            break
    if not ph:
        continue
    pre = (ph[0][0] - rows[e][1]) / 1e6
    gaps = sorted(((ph[j][0] - ph[j - 1][1]) / 1e6 for j in range(1, len(ph))), reverse=True)[:3]
    wall = (ph[-1][1] - ph[0][0]) / 1e6
    busy = sum(r[1] - r[0] for r in ph) / 1e6
    att = sum(r[1] - r[0] for r in ph if r[2].startswith("astral_ink_attn_split")) / 1e6
    print("phase %d: %d kernels, wall %.1f ms, kernels %.1f ms (%.0f%%), split attention %.1f ms; %.1f ms from the prefill's last attention kernel, largest gaps %s ms" % (b, len(ph), wall, busy, 100 * busy / max(wall, 1e-9), att, pre, " / ".join("%.1f" % g for g in gaps)))

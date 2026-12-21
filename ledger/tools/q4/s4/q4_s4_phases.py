#!/usr/bin/env python3
"""v3.0.489 S4 step 1: the sampling phase after each verify in a windowed nsys export (graph mode: graph executions are not in
the export, eager kernels and copies are). A phase is a run of astral_q4_sample_cand launches less than 1 ms apart; it
spans from the H2D just before its first launch to the last copy after its last launch, before the next other kernel.
Per phase: launches, sample_cand kernel time, device-to-host copies (count, time), wall; and the eager draft phase (astral_dsp_*
kernels and the copies between them). Usage: python3 -I q4_s4_phases.py <export.sqlite>"""
import collections, sqlite3, statistics as st, sys
db = sqlite3.connect(sys.argv[1])
names = dict(db.execute("select id, value from StringIds"))
ev = [(s, e, names.get(n, str(n))) for s, e, n in db.execute("select start, end, shortName from CUPTI_ACTIVITY_KIND_KERNEL")]
ev += [(s, e, "cpy%d:%d" % (k, b)) for s, e, k, b in db.execute("select start, end, copyKind, bytes from CUPTI_ACTIVITY_KIND_MEMCPY")]
ev.sort()
ph, cur = [], None
for i, (s, e, n) in enumerate(ev):
    if "sample_cand" in n:
        if cur and s - cur["last_e"] < 1e6:
            cur["k"].append(i); cur["last_e"] = e
        else:
            if cur: ph.append(cur)
            cur = {"k": [i], "last_e": e}
if cur: ph.append(cur)
rows = []
for p in ph:
    i0, i1 = p["k"][0], p["k"][-1]
    a = ev[i0 - 1][0] if i0 > 0 and ev[i0 - 1][2].startswith("cpy1") else ev[i0][0]
    j = i1 + 1
    while j < len(ev) and ev[j][2].startswith("cpy"):
        j += 1
    b = ev[j - 1][1]
    seg = ev[i0:j]
    kt = sum(e - s for s, e, n in seg if "sample_cand" in n)
    d2h = [(s, e) for s, e, n in seg if n.startswith("cpy2")]
    rows.append((len(p["k"]), kt / 1e3, len(d2h), sum(e - s for s, e in d2h) / 1e3, (b - a) / 1e3))
n = len(rows)
print("sampling phases %d" % n)
print("  launches per phase: %s" % sorted(collections.Counter(r[0] for r in rows).items()))
for lab, k in (("sample_cand kernel us", 1), ("D2H copies", 2), ("D2H copy us", 3), ("phase wall us", 4)):
    v = [r[k] for r in rows]
    print("  %-22s mean %7.1f  median %7.1f  p90 %7.1f" % (lab, st.mean(v), st.median(v), sorted(v)[9 * n // 10]))
# draft phases: runs of astral_dsp_* / q8 draft kernels with copies, starting at a dsp kernel, ending before copy_chunks or a gap > 1 ms
dp, cur = [], None
for i, (s, e, n) in enumerate(ev):
    isd = n.startswith("astral_dsp") or n.startswith("astral_gemv_q8_0")
    if isd or (cur and n.startswith("cpy2") and s - cur[1] < 50e3):
        if cur and s - cur[1] < 200e3:
            cur[1] = e; cur[2] += 1 if n.startswith("cpy2") else 0; cur[3] += (e - s) if isd else 0
        elif isd:
            if cur: dp.append(cur)
            cur = [s, e, 0, e - s]
if cur: dp.append(cur)
dw = [(c[1] - c[0]) / 1e3 for c in dp]; dk = [c[3] / 1e3 for c in dp]; dc = [c[2] for c in dp]
print("draft phases %d: wall mean %.1f median %.1f; kernel us mean %.1f; D2H copies mean %.1f" % (len(dp), st.mean(dw), st.median(dw), st.mean(dk), st.mean(dc)))
cc = [(e - s) / 1e3 for s, e, n in ev if "copy_chunks" in n]
print("copy_chunks launches %d mean %.1f us" % (len(cc), st.mean(cc)))
eag = collections.Counter()
for s, e, n in ev:
    if not n.startswith("cpy"):
        eag[n[:40]] += e - s
print("eager kernel time by name (ms over the window):")
for k, v in eag.most_common(14):
    print("  %8.1f  %s" % (v / 1e6, k))
span = (ev[-1][1] - ev[0][0]) / 1e9
print("window %.1f s" % span)

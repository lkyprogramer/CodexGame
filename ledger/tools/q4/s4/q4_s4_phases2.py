import sqlite3, sys, statistics as st, collections
db = sqlite3.connect(sys.argv[1])
names = dict(db.execute("select id, value from StringIds"))
ev = [(s, e, names.get(n, str(n))) for s, e, n in db.execute("select start, end, shortName from CUPTI_ACTIVITY_KIND_KERNEL")]
ev += [(s, e, "cpy%d:%d" % (k, b)) for s, e, k, b in db.execute("select start, end, copyKind, bytes from CUPTI_ACTIVITY_KIND_MEMCPY")]
ev.sort()
ph, cur = [], None
for i, (s, e, n) in enumerate(ev):
    if "sample_cand" in n:
        if cur and s - cur[-1][1] < 1e6: cur.append((i, e))
        else:
            if cur: ph.append(cur)
            cur = [(i, e)]
if cur: ph.append(cur)
by = collections.defaultdict(list)
for p in ph:
    i0, i1 = p[0][0], p[-1][0]
    a = ev[i0 - 1][0] if ev[i0 - 1][2].startswith("cpy1") else ev[i0][0]
    j = i1 + 1
    while j < len(ev) and ev[j][2].startswith("cpy"): j += 1
    b = ev[j - 1][1]
    seg = [x for x in ev[i0 - 1:j] if x[0] >= a]
    kt = sum(e - s for s, e, n in seg if "sample_cand" in n)
    ct = sum(e - s for s, e, n in seg if n.startswith("cpy"))
    nc = sum(1 for s, e, n in seg if n.startswith("cpy"))
    prev = ev[i0 - 2][1] if ev[i0 - 1][2].startswith("cpy1") else ev[i0 - 1][1]
    nxt = ev[j][0] if j < len(ev) else b
    by[len(p)].append(((b - a) / 1e3, kt / 1e3, ct / 1e3, nc, (a - prev) / 1e3, (nxt - b) / 1e3))
tot = sum(len(v) for v in by.values())
for k in sorted(by):
    v = by[k]
    m = lambda i: st.mean(x[i] for x in v)
    md = lambda i: st.median(x[i] for x in v)
    print("launches %d: phases %4d (%.1f%%)  wall %.1f (med %.1f)  kernel %.1f  copies %.1f x %.1f  other %.1f  gap before med %.1f  gap after med %.1f" % (k, len(v), 100 * len(v) / tot, m(0), md(0), m(1), m(3), m(2) / max(m(3), 1e-9), m(0) - m(1) - m(2), md(4), md(5)))
k1 = [(e - s) / 1e3 for s, e, n in ev if "sample_cand" in n]
print("sample_cand per launch mean %.1f median %.1f" % (st.mean(k1), st.median(k1)))

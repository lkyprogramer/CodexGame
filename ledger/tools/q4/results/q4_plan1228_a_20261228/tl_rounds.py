#!/usr/bin/env python3
"""r28 item 7: real sampled rounds from the nsys windows (server D, replayed task requests). A round ends at the end of a full LM head launch
(astral_gemv_q8_0*, grid >= 2050) and holds everything since the last one. Prefill (rounds with any kernel launch family seen < 5% of rounds or a
span > 25 ms) is dropped. usage: tl_rounds.py <out.json> <sqlite>..."""
import collections, json, sqlite3, statistics as st, sys
fam = {'astral_gemv_q8_0': 1, 'astral_gemv_q8_0_x2r4': 2, 'astral_gemv_q8_0_x4r4': 4, 'astral_gemv_q8_0_x8r4': 8}
def union(iv):
    t, ce = 0, -1
    for s, e in sorted(iv):
        if e > ce: t += e - max(s, ce); ce = e
    return t
R = []
for f in sys.argv[2:]:
    db = sqlite3.connect(f)
    rows = db.execute("select s.value,k.start,k.end,k.gridX,k.streamId from CUPTI_ACTIVITY_KIND_KERNEL k join StringIds s on k.shortName=s.id order by k.start").fetchall()
    cur, first = [], True
    for r in rows:
        cur.append(r)
        if r[0] in fam and r[3] >= 2050:
            if not first: R.append((fam[r[0]], cur, r[4]))
            cur, first = [], False
print('rounds', len(R), collections.Counter(r[0] for r in R))
med = {}
for w in (1, 2, 4, 8):
    n = [len(c) for x, c, _ in R if x == w]
    if n: med[w] = st.median(n)
K = []
for w, c, m in R:
    span = (c[-1][2] - c[0][1]) / 1e6
    if span < 25 and abs(len(c) - med[w]) < .15 * med[w]: K.append((w, c, m, span))
print('kept', len(K), 'kernels per round', med)
out = {'rounds': len(K), 'by_width': {}, 'kernels': {}}
for w in (1, 2, 4, 8):
    x = [k for k in K if k[0] == w]
    if not x: continue
    sp = [k[3] for k in x]; mb = [union([(r[1], r[2]) for r in k[1] if r[4] == k[2]]) / 1e6 for k in x]; al = [union([(r[1], r[2]) for r in k[1] if r[0] != 'astral_q4_read_ahead']) / 1e6 for k in x]
    out['by_width'][w] = dict(n=len(x), span=st.median(sp), main_busy=st.median(mb), busy_no_ra=st.median(al)); print('width', w, {a: round(b, 3) for a, b in out['by_width'][w].items()})
t = collections.defaultdict(lambda: collections.defaultdict(float)); n = collections.Counter(k[0] for k in K); cnt = collections.Counter()
for w, c, m, _ in K:
    for r in c: t[r[0]][w] += (r[2] - r[1]) / 1e6; cnt[r[0]] += 1
tot = {k: sum(v.values()) / len(K) for k, v in t.items()}
print('%-34s %8s %6s  ' % ('kernel', 'ms/round', 'calls') + ' '.join('w%d' % w + ' ' * 5 for w in (1, 2, 4, 8)))
for k in sorted(tot, key=lambda k: -tot[k]):
    out['kernels'][k] = dict(ms=tot[k], calls=cnt[k] / len(K), **{'w%d' % w: t[k][w] / n[w] for w in n})
    if tot[k] > .02: print('%-34s %8.3f %6.1f  ' % (k, tot[k], cnt[k] / len(K)) + ' '.join('%6.3f ' % (t[k][w] / max(n[w], 1)) for w in (1, 2, 4, 8)))
json.dump(out, open(sys.argv[1], 'w'), indent=1)

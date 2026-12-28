"""python3 -I sweep_sum.py <dir>: why drafts are rejected, from the candidates of every anchor (qwen4-spec --sweep) and the real rounds."""
import collections, glob, json, math, os, sys
V = set(int(x) for x in open(os.path.expanduser('~/qwen4-prod/draft_vocab_freq64k.txt')).read().split())
C = collections.defaultdict(collections.Counter); Q = []; rank = collections.Counter(); row = collections.defaultdict(collections.Counter); same = tot = 0
for f in sorted(glob.glob(sys.argv[1] + '/*.sw.json')):
    m = json.load(open(f.replace('.sw.json', '.json'))); ids = list(map(int, open(f.replace('.sw.json', '.ids')).read().split()))
    A = {a['anchor_pos']: a for a in json.load(open(f))['sweep']['anchors']}
    for c0, d, acc, kept, pu, vu, lk in m['rounds']:
        if lk or not d or c0 not in A: continue
        a = A[c0]; assert a['anchor'] == ids[c0], (f, c0)
        c = C[m['src']]; c['rounds'] += 1
        if acc == len(d): c['full'] += 1; continue
        t = ids[c0 + 1 + acc]
        if t == d[acc]: c['same'] += 1; continue
        tot += 1; e = acc; cand = a['cands'][e]
        w = 'outside vocab' if t not in V else 'outside candidates' if t not in cand else 'in candidates'
        c[w] += 1; row[e][w] += 1
        if d[acc] in cand: same += 1
        if w == 'in candidates' and e < len(a['scores']) and a['path'][:e] == d[:e]:
            s = [x / 0.7 for x in a['scores'][e]]; z = max(s); s = [math.exp(x - z) for x in s]; q = s[cand.index(t)] / sum(s)
            Q.append(q); rank[1 + sum(x > s[cand.index(t)] for x in s)] += 1
for k, c in C.items(): print(k, dict(c))
print('rejections', tot, 'rejected draft is itself among the candidates of the sweep', same)
print('by row', {k: dict(v) for k, v in sorted(row.items())})
Q.sort(); n = len(Q)
if n: print('in candidates: chance the draft gave the token, quartiles', [round(Q[int(n * x)], 3) for x in (.1, .25, .5, .75, .9)], 'n', n, 'rank', sorted(rank.items()))

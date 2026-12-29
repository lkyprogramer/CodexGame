#!/usr/bin/env python3
"""r29 step 4: near_sum.py <dir>: nearnames.score of every replicate, and paired differences of pair_right by world with a two-level bootstrap."""
import glob, json, os, random, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nearnames as N
q = sys.argv[1]; items = N.E.read_jsonl(q + '/items.jsonl'); W = {}
wid = {it['id']: (it['meta']['world'], it['meta']['variant'], it['depth']) for it in items}
tot = {}
for f in sorted(glob.glob(q + '/ev_*.jsonl')):
    a, r = os.path.basename(f)[3:-6].split('.'); runs = N.E.read_jsonl(f); s = N.score(items, runs)
    for part in s:
        t = tot.setdefault((a, part), {}); 
        for k, v in s[part].items():
            if isinstance(v, dict): t[k] = {x: t.get(k, {}).get(x, 0) + y for x, y in v.items()}
            else: t[k] = t.get(k, 0) + v
    ok = {}
    for x in runs: w, v, d = wid[x['id']]; ok.setdefault((w, d), {})[v] = x['grade'] == 'pass'
    for (w, d), o in ok.items(): W.setdefault(a, {}).setdefault((w, d), []).append(o)
    print(a, r, 'tokens', sum(x['completion_tokens'] or 0 for x in runs), json.dumps({k: s['depth 2-6'][k] for k in ('passed', 'pair_right')}))
for (a, part), t in sorted(tot.items()): print(a, part, json.dumps(t))
def diff(a, b, f, deep=False):
    ks = [k for k in W[a] if (k[1] == 8) == deep]; rnd = random.Random(29)
    def one(keys, boot):
        x = y = n = m = 0
        for k in keys:
            A, B = W[a][k], W[b][k]
            if boot: A, B = [rnd.choice(A) for _ in A], [rnd.choice(B) for _ in B]
            x += sum(map(f, A)) / len(A); y += sum(map(f, B)) / len(B); n += 1
        return (y - x) / n * 100
    s = sorted(one([rnd.choice(ks) for _ in ks], True) for _ in range(4000)); return '%+.1f points [%+.1f, %+.1f]' % (one(ks, False), s[100], s[3899])
for a, b in (('R0', 'E'), ('R0', 'A'), ('E', 'A'), ('R0t', 'At')):
    if a in W and b in W:
        print(a, '->', b, 'pair_right', diff(a, b, lambda o: o['orig'] and o['swap']), '| all four', diff(a, b, lambda o: all(o.values())), '| split', diff(a, b, lambda o: o['split']), '| depth 8 pair', diff(a, b, lambda o: o['orig'] and o['swap'], True))

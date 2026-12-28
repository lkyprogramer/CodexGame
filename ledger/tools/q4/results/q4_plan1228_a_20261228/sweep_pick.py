"""Picks requests for the draft sweep: python3 -I sweep_pick.py <out dir> <n> <requests.jsonl> ...
Per file n requests with at least 200 output tokens, spread over the prompt lengths; writes <k>.ids (prompt + at most 900 output tokens) and <k>.json (rounds)."""
import json, os, random, sys
out, n = sys.argv[1], int(sys.argv[2]); os.makedirs(out, exist_ok=True); k = 0
for f in sys.argv[3:]:
    v = []
    for l in open(f):
        if '"request_end"' not in l: continue
        d = json.loads(l)['data']
        if len(d['tokens']) >= 200 and d.get('round_log'): v.append(d)
    v.sort(key=lambda d: len(d['prompt'])); rnd = random.Random(28)
    m = len(v) // n
    for i in range(n):
        d = v[i * m + rnd.randrange(max(m, 1))]; t = d['tokens'][:900]; p = d['prompt']
        open('%s/%d.ids' % (out, k), 'w').write(' '.join(map(str, p + t)))
        json.dump({'src': os.path.basename(os.path.dirname(f)), 'prompt': len(p), 'out': len(t), 'rounds': [r[:7] for r in d['round_log'] if r[0] + 9 < len(p) + len(t)]}, open('%s/%d.json' % (out, k), 'w')); k += 1
print(k)

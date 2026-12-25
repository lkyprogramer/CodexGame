"""Check that every evidence record parses, its source file exists and the quote is a verbatim substring.
usage: python3 -IB verify.py <repo root> <jsonl>..."""
import json, sys, collections
root = sys.argv[1].rstrip('/') + '/'
cache, bad, n, ids = {}, 0, 0, collections.Counter()
def read(p):
    if p not in cache:
        if len(cache) > 40: cache.pop(next(iter(cache)))
        try: cache[p] = open(root + p, encoding='utf-8', errors='replace').read()
        except OSError: cache[p] = None
    return cache[p]
for f in sys.argv[2:]:
    for line in open(f, encoding='utf-8'):
        if not line.strip(): continue
        e = json.loads(line); n += 1; ids[e['id']] += 1
        for pk, qk in (('path', 'quote'), ('pred_path', 'pred_quote')):
            if e.get(pk):
                t, q = read(e[pk]), e.get(qk, '')
                if t is None or not 12 <= len(q) <= 260 or q not in t:
                    bad += 1; print('BAD', e['id'], pk, e[pk], q[:80])
dup = [i for i, c in ids.items() if c > 1]
print('checked', n, 'bad', bad, 'duplicate ids', dup)
sys.exit(1 if bad or dup else 0)

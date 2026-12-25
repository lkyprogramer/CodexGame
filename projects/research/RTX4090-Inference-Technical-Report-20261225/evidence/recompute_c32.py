"""Recompute per-family C32 results from the archived A100 metrics. Read-only, CPU only.
usage: python3 -IB recompute_c32.py <repo root>"""
import gzip, json, sys, collections
root = sys.argv[1].rstrip('/') + '/projects/inkling/Colab_A100_Loop_Exploration_20261224/metrics/d1/'
d = json.load(gzip.open(root + 'g3_confirm_results.json.gz'))
fam = [json.loads(l)['family'] for l in open(root + 'formal_confirm.jsonl') if l.strip()]
order = list(dict.fromkeys(fam))
def row(name, r):
    assert len(r['nlls']) == len(fam)
    ok = collections.Counter(); nll = collections.defaultdict(list)
    for f, e, x in zip(fam, r['exacts'], r['nlls']):
        ok[f] += bool(e); nll[f].append(x)
    print(f"{name:34s} NLL {r['mean_nll']:.3f}  correct {sum(ok.values()):2d}/64  " +
          '  '.join(f"{f} {ok[f]:2d}/16 {sum(nll[f])/len(nll[f]):.3f}" for f in order))
def leaf(o): return isinstance(o, dict) and 'nlls' in o
def walk(name, o):
    if leaf(o): row(name, o)
    elif isinstance(o, dict):
        for k, v in o.items():
            if isinstance(v, dict): walk((name + ' ' + str(k)).strip(), v)
for part, title in (('part_a', 'A: batch 16'), ('part_b', 'B: batch 1'), ('part_d_transfer_M', 'D: delta moved to Mini')):
    print('==', title); walk('', d[part])
print('== C: OOD, n =', len(d['part_c_ood']['case_ids']))
o = d['part_c_ood']; print('R2', round(o['B0']['mean_nll'], 3), 'R3', round(o['F3']['mean_nll'], 3))
for k, v in o['arms'].items():
    q = v if leaf(v) else v.get('R2') if isinstance(v, dict) else None
    if q: print(k, 'R2', round(q['mean_nll'], 3))

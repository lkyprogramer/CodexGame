import json,sys,statistics,math,random
from pathlib import Path
data={}; totals={}; diffs={}
for arm in ['A1','B1','B2','A2']:
    rows=[json.loads(x) for x in (Path(sys.argv[1])/(arm+'_eval.jsonl')).read_text().splitlines()]
    assert len(rows)==208 and all(x['grade'] in ['pass','fail','unknown'] for x in rows)
    ids=[x.get('id',x.get('item_id')) for x in rows]
    assert len(set(ids))==208
    data[arm]={k:int(x['grade']=='pass') for k,x in zip(ids,rows)}
    totals[arm]={c:sum(r['grade']==c for r in rows) for c in ['pass','fail','unknown']}
keys=sorted(data['A1'])
assert all(sorted(d)==keys for d in data.values())
for a,b in [('A1','A2'),('B1','B2'),('A1','B1'),('A2','B2')]:
    score=[data[b][k]-data[a][k] for k in keys]
    m,n=score.count(1),score.count(-1)
    p=min(1,2*sum(math.comb(m+n,i) for i in range(min(n,m)+1))/(2**(m+n)))
    diffs[a+'-'+b]={"improved":m,"regressed":n,"paired_exact_p":round(p,5)}
d=[(data['B1'][k]+data['B2'][k]-data['A1'][k]-data['A2'][k])/2 for k in keys]
r=random.Random(1)
bs=sorted(100*sum(r.choices(d,k=len(d)))/len(d) for _ in range(10000))
print(json.dumps({'arms':totals,'pairs':diffs,'delta_pp':round(100*statistics.mean(d),4),'paired_bootstrap_95_pp':[round(bs[j],4) for j in [250,9750]]},indent=2))

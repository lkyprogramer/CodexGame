from pathlib import Path
from statistics import median, mean
import json, math, sys, hashlib
root=Path(sys.argv[1])
arms={}
for arm in ['1.A','2.B','3.B','4.A']:
    path=root/(arm+'.jsonl')
    rows=list(map(json.loads,path.open()))
    assert len(rows)==776 and len({r["i"] for r in rows})==776 and len({r["task"] for r in rows})==54
    assert all(r["status"]==200 and r["out"]==r["want"] for r in rows)
    first=sorted(r['first_s'] for r in rows if r['first_s'] is not None)
    arms[arm]={"data":{r['i']:r for r in rows},"stats":{"samples":len(rows),"sha256":hashlib.sha256(path.read_bytes()).hexdigest(),"out":sum(r["out"] for r in rows),"s":round(sum(r["s"] for r in rows),4),"cached_n":sum(r["cached"] is not None for r in rows),"cached":sum(r["cached"] or 0 for r in rows),"first_n":len(first),"first_ms_p50":round(1000*median(first),2) if first else None,"first_ms_p95":round(1000*first[math.ceil(.95*len(first))-1],2) if first else None}}
base=arms['1.A']['data']
for arm,run in arms.items():
    data=run['data']
    assert set(base)==set(data) and all(data[i]['task']==base[i]['task'] and data[i]['out']==base[i]['out'] for i in data)
    run['stats']['cache_changed_vs_A1']=sum(data[i]['cached']!=base[i]['cached'] for i in data)
print(json.dumps({arm:v['stats'] for arm,v in arms.items()},indent=2))

import json, sys, collections, pathlib
r=pathlib.Path(sys.argv[1])
rows=list(map(json.loads,open(sys.argv[2])))
tasks=collections.defaultdict(dict)
for row in rows:
    t=tasks[row["task"]]
    t["other_s"]=row["other_s"]
    t["n"]=t.get("n",0)+1
for arm in ("1.A","2.B","3.B","4.A"):
    seen=collections.Counter()
    for x in map(json.loads,(r/(arm+'.jsonl')).open()):
        t=tasks[x['task']]
        t[arm]=t.get(arm,0)+x["s"]
        seen[x['task']]+=1
    assert all(seen[k]==t["n"] for k,t in tasks.items())
print(json.dumps({k:{m:round(v,6) for m,v in vals.items()} for k,vals in tasks.items()},indent=1,sort_keys=True))

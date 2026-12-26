from pathlib import Path
import json,sys,collections
a,b=map(Path,sys.argv[1:])
for test in ('ref','par4'):
 rows=[]
 for p,f in ((a,'A'),(b,'B')):
    data={r['i']:r for r in map(json.loads,(p/(f+'_'+test+'.jsonl')).open())}
    assert len(data)==30 and all(r.get("finish") for r in data.values())
    rows.append(data)
    print(test, f, "finished",len(data),"out",sum(r['out'] for r in data.values()),"cached",sum(r.get('cached') or 0 for r in data.values()))
 print(test,"same delta",sum(x.get("deltas")==rows[1][i].get("deltas") for i,x in rows[0].items()),"same cached",sum(x.get("cached")==rows[1][i].get("cached") for i,x in rows[0].items()))

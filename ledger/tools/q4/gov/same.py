import json,sys
d,s=sys.argv[1],sys.argv[2]; arms=sys.argv[3:]
def rows(a): return [json.loads(l) for l in open(f"{d}/{a}_{s}.jsonl")]
v={a:rows(a) for a in arms}; drop=("ms","time","ttft","id","t0","t1","wall","start","end","sec","created","rate","tps","first","last")
def key(x): return {k:w for k,w in x.items() if not any(p in k.lower() for p in drop)}
b=arms[0]; print("fields", sorted(v[b][0].keys()))
for a in arms[1:]:
    n=len(v[b]); same=sum(json.dumps(key(x),sort_keys=True)==json.dumps(key(y),sort_keys=True) for x,y in zip(v[b],v[a])); print(f"{s} {b} {a}: {same}/{n} same, lengths {n} {len(v[a])}")
    for i,(x,y) in enumerate(zip(v[b],v[a])):
        df=[k for k in key(x) if key(x)[k]!=key(y).get(k)]
        if df: print("  first differing",i,df); break

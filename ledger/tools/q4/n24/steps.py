
import json,sys,statistics as st
# propose and verify times by rows of an arm's rounds
d,s,arms=sys.argv[1],sys.argv[2],sys.argv[3:]
for a in arms:
    R=[json.loads(l)["data"] for l in open(f"{d}/{a}_{s}_requests.jsonl")]
    r=[y for x in R if "round_log" in x for y in x["round_log"][2:]]
    p=[y[4] for y in r if y[4]]; 
    if not r: print(a,"no rounds"); continue
    v={k:[y[5] for y in r if len(y[1])==k-1 and not y[6]] for k in (1,2,4,6,8)}
    print(a,"rounds",len(r),"kept %.3f"%(sum(y[3] for y in r)/len(r)),"propose p50 %.0f mean %.0f"%(st.median(p),st.mean(p)),"verify p50 "+" ".join(f"{k}:{st.median(x):.0f}" for k,x in v.items() if len(x)>2))

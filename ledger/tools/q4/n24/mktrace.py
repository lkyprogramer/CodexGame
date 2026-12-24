
import json
o=open("runs/q4/n24/cap/trace.jsonl","w"); want=[(24000,36000),(110000,140000)]; n=0
for l in open("runs/q4/n24/cap/pi.jsonl"):
    if not want: break
    x=json.loads(l)
    if x["hold"]: continue
    c=sum(len(json.dumps(m)) for m in x["body"]["messages"])
    if want[0][0]<c<want[0][1] and x["body"].get("reasoning_effort") in ("high","xhigh"):
        x["body"]["max_completion_tokens"]=1200; o.write(json.dumps(x)+"\n"); n+=1; want.pop(0)
print("trace requests",n)

import json,sys
d=sys.argv[1]
for a in sys.argv[2:]:
    x=[r["data"] for r in map(json.loads,open(f"{d}/{a}_requests.jsonl")) if r.get("event")=="request_end"]
    x=[i for i in x if i.get("rounds") and i.get("reused_tokens",0)>60000]
    D=sum(i["decode_ms"] for i in x); O=sum(i["own_ms"][1] for i in x); M=sum(i["merged_ms"] for i in x); n=sum(i["worker_enqueued_tokens"] for i in x); r=sum(i["rounds"] for i in x); mr=sum(i["merged"][0] for i in x); ms=sum(i["merged"][1] for i in x); mw=sum(i["merged"][2] for i in x)
    P=sum(i["prefill_ms"] for i in x); F=sum(i["first_ms"] for i in x); B=sum(i["between_ms"] for i in x); G=sum(i["aside"][1] for i in x)
    print("%-6s warm %d tokens %d rounds %d | decode %.1f s = merged %.1f + own alone %.1f + waiting %.1f (between %.1f aside %.1f) | merged rounds %.0f%%, %.2f sessions %.2f rows %.2f ms | alone %.2f ms a round | tokens a round %.2f | prefill %.0f ms, new %d, first %.0f ms"%(a,len(x),n,r,D/1e3,M/1e3,(O-M)/1e3,(D-O)/1e3,B/1e3,G/1e3,100*mr/r,ms/max(1,mr),mw/max(1,mr),M/max(1,mr),(O-M)/max(1,r-mr),n/r,P/len(x),sum(i["prompt_tokens"]-i["reused_tokens"] for i in x)/len(x),F/len(x)))

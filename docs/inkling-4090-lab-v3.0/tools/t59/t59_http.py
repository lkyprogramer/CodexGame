
import json,sys,urllib.request
U=sys.argv[1]
def post(p,b): return json.load(urllib.request.urlopen(urllib.request.Request(U+p,json.dumps(b).encode(),{"Content-Type":"application/json"}),timeout=300))
tools=[{"type":"function","function":{"name":n,"description":d,"parameters":{"type":"object","properties":{"path":{"type":"string"}},"required":["path"]}}} for n,d in (("read_file","Read a file"),("run_tests","Run the tests in a directory"))]
def call(msgs): 
    r=post("/v1/chat/completions",{"messages":msgs,"tools":tools,"max_tokens":1500,"reasoning_effort":"low","temperature":0})
    return r["choices"][0],r["usage"]
m=[{"role":"user","content":"First call read_file on a.txt. After its result, call run_tests on src. Use the tools, one at a time."}]
ids=[];names=[];ok=True
for res in ("hello","2 tests passed"):
    c,u=call(m); print(c["finish_reason"],u,json.dumps(c["message"])[:400])
    tc=c["message"].get("tool_calls") or []
    if not tc: ok=False; break
    ids+=[t["id"] for t in tc]; names+=[t["function"]["name"] for t in tc]
    m.append({k:v for k,v in c["message"].items() if v is not None}); m+=[{"role":"tool","tool_call_id":t["id"],"content":res} for t in tc]
if ok:
    c,u=call(m); print(c["finish_reason"],u,json.dumps(c["message"])[:400])
print("ids",ids,"names",names); ok=ok and len(set(ids))==len(ids) and names[:2]==["read_file","run_tests"]
print("T59_HTTP",ok); sys.exit(0 if ok else 1)

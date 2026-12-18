
import json,socket,struct,sys,time,urllib.error,urllib.request
U=sys.argv[1]; H,PORT=U.split("//")[1].split(":")
C="/v1/completions"
def req(b,p=C): return urllib.request.Request(U+p,json.dumps(b).encode(),{"Content-Type":"application/json"})
def post(b,p=C):
    try: return 200,json.load(urllib.request.urlopen(req(b,p),timeout=300))
    except urllib.error.HTTPError as e: return e.code,None
def stream(b,p=C):
    out="";fin=None
    for l in urllib.request.urlopen(req(dict(b,stream=True),p),timeout=300):
        l=l.decode().strip()
        if l.startswith("data: ") and l!="data: [DONE]":
            for c in json.loads(l[6:])["choices"]:
                out+=c.get("text") or (c.get("delta") or {}).get("content") or ""; fin=c["finish_reason"] or fin
    return out,fin
def raw(b):
    s=socket.create_connection((H,int(PORT))); d=json.dumps(b).encode()
    s.sendall(b"POST /v1/completions HTTP/1.1\r\nContent-Length: %d\r\n\r\n"%len(d)+d); return s
B=dict(prompt="Write a short story about a lighthouse.",temperature=0,ignore_eos=True); R={}
u=post(dict(B,max_completion_tokens=None,max_tokens=7))[1]
R["null budget uses max_tokens"]=u["usage"]["completion_tokens"]==7
R["400"]=[post(dict(B,**x))[0] for x in (dict(max_tokens=0),dict(max_tokens=-1),dict(max_tokens=1.5),dict(max_tokens="8"),dict(stop=3,max_tokens=4),dict(stop=["a",1],max_tokens=4))]==[400]*6
full=post(dict(B,max_tokens=64))[1]["choices"][0]["text"]
for n,stop in (("stop across tokens",full[60:75]),("stop not reached",full[60:70]+"#@zz")):
    a=post(dict(B,max_tokens=64,stop=[stop]))[1]["choices"][0]; t,f=stream(dict(B,max_tokens=64,stop=[stop]))
    R[n]=a["text"]==t and f==a["finish_reason"] and t==full.split(stop)[0]
m=dict(messages=[{"role":"user","content":"Count from 1 to 20, separated by commas."}],max_tokens=200,temperature=0,reasoning_effort="none")
c=post(m,"/v1/chat/completions")[1]["choices"][0]["message"]["content"]; s=c[10:14]
R["chat stop stream"]=stream(dict(m,stop=s),"/v1/chat/completions")[0]==c.split(s)[0]
t0=time.time(); post(dict(B,max_tokens=3)); base=time.time()-t0
for n,k in (("non-stream disconnect frees the GPU",{}),("stream disconnect frees the GPU",{"stream":True})):
    R[n]=True
    # A client that goes away either resets the connection (RST) or just closes it (FIN). A FIN is
    # also how a client ends its write half while it still reads, so the server may only act on it
    # after a write to the peer fails. Both must free the GPU.
    for style in ("fin","rst"):
        with raw(dict(B,max_tokens=6000,**k)) as x:
            time.sleep(1.5)
            if style=="rst": x.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
        time.sleep(0.5)
        t0=time.time(); post(dict(B,max_tokens=3)); d=time.time()-t0; R[n]&=d<base+2; print(n,style,round(d,2),"idle",round(base,2))
for k,v in R.items(): print(v,k)
ok=all(R.values()); print("T59B",ok); sys.exit(0 if ok else 1)

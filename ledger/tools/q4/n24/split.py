
import json, os
N="runs/q4/n24/cap/"
def split(src, k):
    L=open(N+src+".jsonl").readlines(); s=[json.loads(l)["s"] for l in L]; size=len(L)/k; part=1; out=None; n=0
    for i,l in enumerate(L):
        if out is None or (n>=size and s[i]!=s[i-1]):
            if out: out.close(); part+=1
            fd=os.open(f"{N}{src}_{part}.jsonl", os.O_WRONLY|os.O_CREAT|os.O_TRUNC, 0o600); out=os.fdopen(fd,"w"); n=0
        out.write(l); n+=1
    print(src,len(L),"parts",part)
split("pi",5); split("pub",2)

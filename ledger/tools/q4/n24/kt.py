
import sys, collections, subprocess
path=sys.argv[1]; mode=sys.argv[2] if len(sys.argv)>2 else "list"
K=[]
for l in open(path):
    if l[0]=="#": continue
    p=l.rstrip("\n").split(" ",13)
    if len(p)<14: continue
    K.append((int(p[0]),int(p[1]),int(p[2]),int(p[3]),int(p[4]),p[13],(int(p[5]),int(p[6]),int(p[7]))))
K.sort()
nm=sorted({k[5] for k in K}); dem=subprocess.run(["c++filt"],input="\n".join(nm),capture_output=True,text=True).stdout.split("\n")
D={u:(d.split("(")[0] if d else u) for u,d in zip(nm,dem)}
# replays: consecutive kernels of one graph
reps=[]; cur=[]
last={}
G=collections.defaultdict(list)
for k in K:
    if k[3]: G[k[3]].append(k)
R=[]
for g,ks in G.items():
    first=ks[0][4]; r=[]
    seen=set()
    for k in ks:
        if k[4] in seen: R.append((g,r)); r=[]; seen=set()
        seen.add(k[4]); r.append(k)
    R.append((g,r))
R.sort(key=lambda x:x[1][0][0])
def busy(r):
    iv=sorted((k[0],k[1]) for k in r); t=0; s,e=iv[0]
    for a,b in iv[1:]:
        if a>e: t+=e-s; s,e=a,b
        else: e=max(e,b)
    return (t+e-s)/1e3
if mode=="list":
    A=collections.defaultdict(list)
    for g,r in R:
        rows=max([k[6][1] for k in r if "conv_silu" in D[k[5]] or "gdn_conv" in D[k[5]]] or [0])
        A[(g,len(r),rows)].append(((max(k[1] for k in r)-r[0][0])/1e3,busy(r),len({k[2] for k in r})))
    for a,v in sorted(A.items(),key=lambda x:-len(x[1])): print("graph %d nodes %d rows %d: n %d span %.0f busy %.0f streams %d"%(*a,len(v),sorted(x[0] for x in v)[len(v)//2],sorted(x[1] for x in v)[len(v)//2],v[0][2]))
    prev=None; gaps=collections.defaultdict(list)
    for g,r in R:
        s=r[0][0]; e=max(k[1] for k in r)
        if prev: gaps[(prev[1],len(r))].append((s-prev[0])/1e3)
        prev=(e,len(r))
    for a,v in sorted(gaps.items(),key=lambda x:-len(x[1]))[:12]: print("gap after %d before %d nodes: n %d p50 %.0f us"%(*a,len(v),sorted(v)[len(v)//2]))
    lone=[k for k in K if not k[3]]; c=collections.Counter(D[k[5]] for k in lone); print("kernels outside graphs",c.most_common(12))
else:
    want=set(int(x) for x in mode.split(",")); rs=[r for g,r in R if g in want]; n=max(len(r) for r in rs); rs=[r for r in rs if len(r)==n]
    W=collections.defaultdict(lambda:[0,0.0,0.0]); idle=0.0; span=0
    for r in rs:
        ev=sorted([(k[0],1,i) for i,k in enumerate(r)]+[(k[1],0,i) for i,k in enumerate(r)]); on=set(); t=ev[0][0]
        for a,b,i in ev:
            if a>t:
                if on:
                    for j in on: W[D[r[j][5]]][2]+=(a-t)/1e3/len(on)
                else: idle+=(a-t)/1e3
            t=a
            (on.add if b else on.discard)(i)
        for k in r: W[D[k[5]]][0]+=1; W[D[k[5]]][1]+=(k[1]-k[0])/1e3
        span+=(max(k[1] for k in r)-r[0][0])/1e3
    m=len(rs); print("replays",m,"nodes",n,"span %.0f idle %.0f us"%(span/m,idle/m))
    for a,v in sorted(W.items(),key=lambda x:-x[1][2])[:70]: print("%-44s n %5.1f sum %7.1f wall %7.1f"%(a[-44:],v[0]/m,v[1]/m,v[2]/m))

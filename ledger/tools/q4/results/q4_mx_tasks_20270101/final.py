import json,random,sys
K=["task","ok","timeout","model_s","wall_s","tool_s","out","out_think","turns","in_new","ttft_sum_s","decode_think_s","decode_text_s","decode_args_s"]
D={}
for l in open(sys.argv[1]):
  r=json.loads(l); D.setdefault(r[0],{}).setdefault(r[1],[]).append(dict(zip(K,r[1:])))
def mg(*gs):
  o={}
  for g in gs:
    for t,v in D.get(g,{}).items(): o.setdefault(t,[]).extend(v)
  return o
M=mg("M1","M2"); A=mg("A_old","A_new"); N=D["A_new"]; T=sorted(M)
assert len(T)==55 and set(A)==set(N)==set(T)
F={"timed-out passes count":lambda r:int(bool(r["ok"])),"timed-out all fail":lambda r:int(bool(r["ok"]) and not r["timeout"])}
def gain(a,ts,f,tasks,seed=31):
  rnd=random.Random(seed); m={t:[f(r) for r in M[t]] for t in ts}; q={t:[f(r) for r in a[t]] for t in ts}
  rate=lambda d,s:100*sum(sum(d[t]) for t in s)/sum(len(d[t]) for t in s)
  e=rate(m,ts)-rate(q,ts); d=[]
  for _ in range(5000):
    s=[rnd.choice(ts) for _ in ts] if tasks else ts
    d.append(100*(sum(sum(rnd.choices(m[t],k=len(m[t]))) for t in s)/sum(len(m[t]) for t in s)-sum(sum(rnd.choices(q[t],k=len(q[t]))) for t in s)/sum(len(q[t]) for t in s)))
  d.sort(); return rate(m,ts),rate(q,ts),e,d[125],d[4874]
for n,f in F.items():
  print("==",n)
  for lab,a,tk in (("all A",A,False),("all A, tasks too",A,True),("new A",N,False)):
    print("  %-18s M %.1f A %.1f gain %+.1f [%+.1f, %+.1f]"%((lab,)+gain(a,T,f,tk)))
  for g,c in (("daily","a"),("java","j"),("code","st"),("c","c")):
    print("  %-18s M %.1f A %.1f gain %+.1f [%+.1f, %+.1f]"%((g,)+gain(A,[t for t in T if t[0] in c],f,False)))
S=lambda d,k:sum(r[k] or 0 for v in d.values() for r in v)
print("== price per solved task (timed-out passes count / all fail)")
for n,d in (("M first 5",D["M1"]),("M second 5",D.get("M2",{})),("M all",M),("A new",N),("A all",A)):
  if not d: continue
  p=list(F.values()); ok,ok2=[sum(f(r) for v in d.values() for r in v) for f in p]; a=sum(map(len,d.values()))
  print("  %-10s %d/%d (%d) model %.1f/%.1f wall %.1f tool %.1f out %.0f think %.0f turns/att %.1f timeouts %d ms/tok %.3f"%(n,ok,a,ok2,S(d,"model_s")/ok,S(d,"model_s")/ok2,S(d,"wall_s")/ok,S(d,"tool_s")/ok,S(d,"out")/ok,S(d,"out_think")/ok,S(d,"turns")/a,sum(bool(r["timeout"]) for v in d.values() for r in v),1e3*(S(d,"decode_think_s")+S(d,"decode_text_s")+S(d,"decode_args_s"))/S(d,"out")))
print("== tool seconds an attempt, largest differences")
av=lambda d,t,k:sum(r[k] or 0 for r in d[t])/len(d[t])
for t in sorted(T,key=lambda t:-abs(av(M,t,"tool_s")-av(N,t,"tool_s")))[:8]:
  print("  %-26s M1 %.0f M2 %s A new %.0f A all %.0f"%(t,av(D["M1"],t,"tool_s"),"%.0f"%av(D["M2"],t,"tool_s") if "M2" in D else "-",av(N,t,"tool_s"),av(A,t,"tool_s")))

import json,sys,glob,collections,statistics as st
D=sys.argv[1]; base=sys.argv[2]
def load(p):
    o=[]
    for l in open(p):
        r=json.loads(l)
        if r['event']=='request_end' and r['data'].get('round_log'): o.append(r['data']['round_log'])
    return o
A={p.split('/')[-1].split('.requests')[0]:load(p) for p in sorted(glob.glob(D+'/*.requests.jsonl'))}
k0=[k for k in A if k.endswith('.'+base)]
ref=A[k0[0]]
for k,v in A.items():
    same=len(v)==len(ref) and all([x[:4] for x in a]==[x[:4] for x in b] for a,b in zip(v,ref))
    print(k,len(v),sum(map(len,v)),'same rounds',same)
def rows(v):
    o=collections.defaultdict(list)
    for q in v:
        for x in q:
          if len(x)>5: o[min(len(x[1])+1,9)].append(x[5])
    return o
S={k:rows(v) for k,v in A.items()}
W=sorted(S[k0[0]])
for w in W: print(w,len(S[k0[0]][w]),{k:(round(st.median(s[w])),round(st.fmean(s[w]))) for k,s in S.items()})
print('sum s',{k:round(sum(sum(x) for x in s.values())/1e6,3) for k,s in S.items()})

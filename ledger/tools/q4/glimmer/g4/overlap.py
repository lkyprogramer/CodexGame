"""v3.0.484: real production requests that ran during the Qwen4 attempts, and extra checks. usage: overlap.py <out dir> <production capture dir> <gateway dir>"""
import sys,json,glob,os
out,cap,g=sys.argv[1:4]; sys.path.insert(0,g); import capture_gw as gw
R={}
for l in open(out+'/runs.jsonl'):
    d=json.loads(l); R[(d['arm'],d['task'],d['rep'])]=d
W=[r for r in R.values() if r['arm']=='qwen']; n=0; s=0.0; hit=set(); tot=0
for x in gw.records(cap):
    if 'times' not in x: continue
    tot+=1; a=x['ts']; b=a+x['times']['end']
    for r in W:
        o=min(b,r['t1'])-max(a,r['t0'])
        if o>0: n+=1; s+=o; hit.add((r['task'],r['rep']))
print('production records %d; overlapping a Qwen4 attempt: %d requests, %.1f s, attempts %s'%(tot,n,s,sorted(hit)))

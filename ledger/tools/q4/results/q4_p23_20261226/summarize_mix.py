import collections,json,math,sys,statistics
from pathlib import Path
d=Path(sys.argv[1])
def q(x,f):
    return round(sorted(x)[math.ceil(len(x)*f)-1],3)
rows={}
for name in ['A1','B1','B2','A2']:
 lines=(d/(name+'_mix.txt')).read_text().splitlines()
 assert len(lines)==5 and lines[-1]=='MIX_OK'
 rows[name]=[json.loads(s) for s in lines[:4]]
 rr=[r['data'] for r in map(json.loads,(d/(name+'_mix_requests.jsonl')).open()) if r['event']=='request_end']
 rr=[r for r in rr if r.get('phase')=='worker']
 assert len(rr)==17 and all(r['finish']=='length' for r in rr)
 print(name,len(rr),'worker completions, classes',dict(collections.Counter(r['class'] for r in rr)))
 print('merged member rounds',sum(x['merged'][0] for x in rr),'growth ms',round(sum(x['grow_ms'] for x in rr),2))
 if name.startswith('B'):
    assert all(0<=r['merged_part_ms']<=r['merged_ms'] and r['io_read_scope']=='process_window' and r['first_ms_scope']=='worker_start_to_first_send' for r in rr)
    print('experienced / apportioned ms',*[round(sum(r[k] for r in rr),3) for k in ('merged_ms','merged_part_ms')])
    print('host read count',sum(r['host_rows'][0] for r in rr))
for subset in (['A1'],['B1'],['B2'],['A2'],['A1','A2'],['B1','B2']):
 r=sum((rows[a] for a in subset),[])
 print(' '.join(subset),'trials',len(r),'total elapsed s',round(sum(x["elapsed_s"] for x in r),3))
 for i,role in enumerate(['main','background','prefill','late_interactive']):
    sessions=[x['roles'][i] for x in r]
    gaps=sum((s['gaps'] for s in sessions),[])
    print(role,'ttft_ms_p95',q([s['ttft_ms'] for s in sessions],.95),'gap_ms_p95',q(gaps,.95),'gap_ms_max',q(gaps,1.0),'n_gaps',len(gaps))
def arrival(x):
    v = [x["ttft_ms"]]
    for t in x["gaps"]:
        v.append(v[-1]+t)
    return v
def combined(names, i):
    return [r["roles"][i] for name in names for r in rows[name]]
for i,role in enumerate(["main","background","prefill","late_interactive"]):
    aa=combined(["A1","A2"],i)
    bb=combined(["B1","B2"],i)
    for title,group in [("A",aa),("B",bb)]:
        print(role,title,"finish_p95_ms",q([x["finish_ms"] for x in group],.95),"longest_silence_including_start_ms",q([max([x["ttft_ms"],*x["gaps"]]) for x in group],1))
        if i==3:
            for x in group:
                gap=max(x['gaps'])
                print(title,"first,largest_gap_after_event,gap_ms,finish_ms",round(x['ttft_ms'],2),1+x['gaps'].index(gap),round(gap,2),round(x['finish_ms'],2))
    if all(len(x['gaps'])==len(y['gaps']) for x,y in zip(aa,bb)):
        delays=[tb-ta for x,y in zip(aa,bb) for ta,tb in zip(arrival(x),arrival(y))]
        print(role,"paired ordinal SSE arrival delta ms from each request's start (B-A)",len(delays),"p50",q(delays,.5),"p95",q(delays,.95),"min",round(min(delays),3),"max",round(max(delays),3))

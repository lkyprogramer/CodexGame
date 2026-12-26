"""On the benchmark host only. The exported report contains counts, never the underlying requests or responses."""
import sys, json, collections, http.client
from pathlib import Path
sys.path.insert(0, str(Path.home() / "inkling-lab-v3/scratch/v2"))
import capture_gw as cg

d, work = map(Path, sys.argv[1:3])
mode = sys.argv[3]
items = list(map(json.loads, (d/"merged.jsonl").open()))
assert len(items)==165
cases = {'j-hot-cache','j-pool-deadlock','j-thread-dump','a-tb1-npm-conflict-resolution'}
rank = {(r['task'], r['rep']):r for r in items if r['task'] in cases or not r['ok']}
times = [r for r in map(json.loads, (d/'runs.jsonl').open()) if (r['task'],r['rep']) in rank and r['arm']=='qwen']
assert len(times)==len(rank)

def chosen():
    for p in sorted((d/'qwen').glob('serve.*/capture')):
        blobs = cg.load_blobs(str(p))
        for x in cg.records(str(p)):
            trial = next((r for r in times if r['t0'] <= x['ts'] <= r['t1']),None)
            if not trial: continue
            t,r = trial['task'],trial['rep']
            if x.get('status')!=200 or 'request' not in x or not x.get('reply',{}).get('complete') or x.get('truncated'):
                yield (t,r,None,None)
                continue
            assert x['path']=='/v1/chat/completions'
            b = cg.restore(x,blobs)
            assert b['stream'] and 'seed' not in b
            yield (t,r,x['reply']['id'],b)

def worker(path):
    for v in map(json.loads, path.open()):
        if v['event']=='request_end' and v['data']['phase']=='worker':
            yield v

if mode=='prepare':
    with (work/'selected.jsonl').open('x') as f:
        filt=set()
        for t,r,rid,b in chosen():
            if rid is not None: filt.add(rid)
            f.write(json.dumps([t,r,rid,b])+'\n')
    raw = {v['request_id']:v for v in worker(d/'requests.jsonl') if v['request_id'] in filt}
    assert len(filt)==len(raw)
    with (work/'original.jsonl').open('x') as f:
        for v in raw.values():
            m=v['data']
            assert m['tokens'] is not None
            print(json.dumps([v['request_id'],v['boot'],m['tokens'],m['prompt_tokens'],m['finish'],m['merged'][0]]),file=f)
    print("selected attempts",len(rank),"workers",len(raw),"generated",sum(len(v['data']['tokens']) for v in raw.values()))
    print("included all attempts on four focus tasks and all other non-passing attempts")
    sys.exit()

original={x[0]:x[1:] for x in map(json.loads,(work/'original.jsonl').open())}
if mode=='serve':
    with (work/(sys.argv[4]+'.map')).open('x') as f:
        for t,r,rid,b in map(json.loads,(work/'selected.jsonl').open()):
            if rid is None: continue
            n = int(rid.split('-')[-1])
            b['seed'] = int(original[rid][0],16) ^ (((n<<40) | (n>>24)) & ((1<<64)-1))
            conn = http.client.HTTPConnection('127.0.0.1',18355,timeout=600)
            conn.request('POST','/v1/chat/completions',json.dumps(b),{'Content-Type':'application/json'})
            response=conn.getresponse()
            assert response.status==200, response.status
            res,_ = cg.assemble(response.read())
            conn.close()
            assert res['complete'] and 'id' in res
            print(json.dumps([rid,res['id']]),file=f,flush=True)
    print("REPLAY_OK")
    sys.exit()
assert mode=='summary'
def readback(arm):
    ids = {y:x for x,y in map(json.loads,(work/(arm+'.map')).open())}
    result = {ids[x['request_id']]:x['data'] for x in worker(work/(arm+'_requests.jsonl'))}
    assert set(result)==set(original)
    return result
a,b=map(readback,'AB')
ct=collections.defaultdict(collections.Counter)
grouped=set()
for t,r,rid,_ in map(json.loads,(work/'selected.jsonl').open()):
    for group in (t,'all', 'solved' if rank[t,r]['ok'] else 'nonpass'):
        stats=ct[group]
        if (group,t,r) not in grouped: stats['attempts']+=1; grouped.add((group,t,r))
        if rid is None: stats['incomplete']+=1; continue
        _,tokens,prompt,finish,merged=original[rid]
        x,y=a[rid],b[rid]
        stats['requests']+=1
        stats['recorded_tokens']+=len(tokens)
        stats['previously_merged']+=int(merged>0)
        stats['same_tokens_AB']+=int(x['tokens']==y['tokens'])
        stats['same_finish_AB']+=int(x['finish']==y['finish'])
        stats['same_prompt_size_all']+=int(x['prompt_tokens']==y['prompt_tokens']==prompt)
        stats['same_tokens_original_A']+=int(tokens==x['tokens'])
        stats['same_tokens_original_B']+=int(tokens==y['tokens'])
        stats['same_finish_all']+=int(x['finish']==y['finish']==finish)
print(json.dumps(ct,sort_keys=True,indent=2))

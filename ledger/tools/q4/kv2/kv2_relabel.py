"""Marks the rows of gate2f's O_follow.jsonl that the request log shows were not continued from the row before (park not empty)."""
import json,os
R=os.path.expanduser('~/inkling-lab-v3/runs/q4/kv2/'); o=R+'gate2h/'
log=[x['data'] for x in map(json.loads,open(R+'gate2f/O_follow_requests.jsonl')) if x.get('event')=='request_end' and 'prompt_tokens' in x.get('data',{})]
rows=[json.loads(l) for l in open(R+'gate2f/O_follow.jsonl')]
at=0; lost={}; n=0
with open(o+'O_follow.jsonl','w') as f:
    for d in rows:
        while not (log[at]['prompt_tokens']==d['prompt'] and log[at]['reused_tokens']==d['cached'] and log[at]['max_tokens']!=8 and log[at]['finish']!='cancelled'): at+=1
        e=log[at]; at+=1; c=d['c']
        if len(d['lin'])==1: lost[c]=False
        elif e['park']!='': lost[c]=True
        if lost.get(c): d['lin']=['?']+d['lin']; n+=1; print('not a reference:',d['i'],d['cached'],e['park'],e['reuse'])
        f.write(json.dumps(d)+'\n')
print(len(rows),'rows,',n,'marked')

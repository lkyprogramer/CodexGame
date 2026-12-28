"""requests that end with 'stop' without any text or tool call after the thinking, over all v2 blocks"""
import glob, json, os
H = os.path.expanduser('~'); C = {'A': [0, 0, 0], 'B': [0, 0, 0]}
for f in sorted(glob.glob(H + '/taskbench/runs/r28_v2*/[01][0-9].[AB]/requests.jsonl')):
    a = f.split('/')[-2][-1]
    for l in open(f):
        if '"request_end"' not in l: continue
        d = json.loads(l)['data']; t = d['tokens']; C[a][0] += 1
        if d['finish'] != 'stop': continue
        i = len(t) - 1 - t[::-1].index(248069) if 248069 in t else None; rest = t if i is None else t[i + 1:]
        if i is None and t and t[0] != 248068 and d.get('worker_enqueued_tokens', 0) and len(t) < 2: pass
        if i is None: C[a][1] += 1; print(f.split('/')[-3:-1], 'no end-of-thinking', len(t), t[-6:], {k: d.get(k) for k in ('prompt_tokens', 'accepted', 'rounds', 'mode')})
        elif len([x for x in rest if x not in (198, 271, 248046, 248045)]) == 0: C[a][2] += 1; print(f.split('/')[-3:-1], 'nothing after thinking', len(t), t[-6:])
print(C)

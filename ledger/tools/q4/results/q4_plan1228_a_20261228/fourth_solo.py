"""r28 item 10: the diverging greedy prompt alone, on the trial binary with the switch off and on."""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import plan, trial, directed_idle
frozen = json.loads(plan.PLAN.read_text()); root = plan.RUN / 'solo'; root.mkdir()
def ends(p): return [r['data'] for r in map(json.loads, open(p)) if r['event'] == 'request_end']
A = {tuple(d['prompt']): d['tokens'] for d in ends(plan.RUN / 'merge/1.A.requests.jsonl')}; B = {tuple(d['prompt']): d['tokens'] for d in ends(plan.RUN / 'merge/2.B.requests.jsonl')}
k = next(k for k in A if A[k] != B[k])
for b, f in (('1.off', None), ('2.on', plan.MERGE)):
    with trial.server(root, b, 'trials', f, frozen, directed_idle.idle) as path:
        for _ in range(2): trial.complete(list(k), 64)
    for d in ends(path): print(b, 'as merged run A', d['tokens'] == A[k], 'as solo run B', d['tokens'] == B[k], 'reuse', d['reused_tokens'], flush=True)
print('SOLO_END')

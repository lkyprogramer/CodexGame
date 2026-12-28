"""Aggregate only numeric per-task outcomes; private fingerprints stay on the bench."""
from collections import Counter, defaultdict
import json
from pathlib import Path
import sys

runroot, destination, rounds, *modes = sys.argv[1:]
rounds = int(rounds)
dest = Path(destination)
table = json.loads((dest / 'v1.json').read_text())
rows = {x['task']: {'tier': x['tier']} for x in table['tasks']}
history = json.loads((dest / 'history.json').read_text())
for task, row in rows.items():
    row['v1'] = history[task]['v1']
    row['priorA'] = history[task]['p1']
    row['priorB'] = history[task]['p23']
counts = {}
for mode in modes:
    print(mode)
    paired = defaultdict(Counter)
    for r in range(1, rounds+1):
        logs = {}
        for arm in 'AB':
            folder = Path(f"{runroot}_{mode}_{arm}{r}")
            logs[arm] = json.loads((folder / "fingerprints.json").read_text())
            records = list(map(json.loads, (folder / 'merged.jsonl').open()))
            assert len(records) == len(rows) and {x["task"] for x in records} == set(rows)
            for x in records:
                t = x["task"]
                assert x["rep"] == r and x["think_level"] == "high"
                rows[t][f'{mode}_{arm}{r}'] = {k:x[k] for k in
                    "ok timeout wall_s model_s tool_s out_think requests tool_errors out in_new".split()}
        for name in rows:
            a,b = logs["A"][name], logs["B"][name]
            counter = paired[name]
            first = None
            for i,(x,y) in enumerate(zip(a,b)):
                if not x or not y:
                    first = first or "incomplete"
                    continue
                same = x['prompt']==y['prompt'] and x['params']==y['params']
                exact = x['output']==y['output'] and x['finish']==y['finish']
                counter['aligned'] += 1
                counter['same_input'] += int(same)
                counter['same_input_same_output'] += int(same and exact)
                counter['same_input_different_output'] += int(same and not exact)
                counter['same_input_cache_diff'] += int(same and x['cached'] != y['cached'])
                if first is None and not same:
                    first = "tool" if x['last_role']==y['last_role']=='tool' and x['last_body']!=y['last_body'] else "input_other"
                if first is None and not exact:
                    first = "output_cache_changed" if x['cached']!=y['cached'] else "output"
            if first is None and len(a)!=len(b):
                first = "length"
            first = first or "all_equal"
            counter[f'first_{first}'] += 1
            if rows[name][f'{mode}_A{r}']['ok'] != rows[name][f'{mode}_B{r}']['ok']:
                counter['grade_split_'+first] += 1
    counts[mode] = dict(paired)
    print(dict(sum(paired.values(), Counter())))
for file,obj in [("live-tasks",rows),("live-branches",counts)]:
    (dest / f'{file}.json').write_text(json.dumps(obj, sort_keys=True, indent=1)+'\n')

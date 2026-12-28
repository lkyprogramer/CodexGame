"""r28 item 10, attribution of the stop: the mix again on 4 fresh servers, B A A B. Prints which fields differ between every pair, never the content."""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import plan, trial, directed_idle
F = ("prompt", "ids", "length", "mode", "finish", "reuse", "committed")
frozen = json.loads(plan.PLAN.read_text()); root = plan.RUN / 'attrib'; root.mkdir(); boots = set(); R = {}; T = {}
for b in ('1.B', '2.A', '3.A', '4.B'):
    with trial.server(root, b, 'trials', plan.MERGE if b.endswith('B') else None, frozen, directed_idle.idle) as path: T[b] = trial.mix(root, b)
    rows, spans = trial.trace_rows(path, 21, boots); R[b] = sorted(rows)
    print(b, 'elapsed', round(T[b]['elapsed_s'], 3), 'max gap', round(T[b]['max_gap_ms'], 1), 'hits', sum(s['hits'] for s in spans), 'multi', sum(s['multiple'] for s in spans), flush=True)
for n, p in (('old1.A', plan.RUN / 'merge/1.A.requests.jsonl'), ('old2.B', plan.RUN / 'merge/2.B.requests.jsonl')): R[n] = sorted(trial.inspect(p, 21)[1] if hasattr(trial, 'inspect') else __import__('gates').inspect(p, 21)[1])
k = list(R)
for i, a in enumerate(k):
    for b in k[i + 1:]:
        d = {}
        for x, y in zip(R[a], R[b]):
            for f, u, v in zip(F, x, y):
                if u != v: d.setdefault(f, []).append(v - u if f == 'committed' else 1)
        print(a, b, d, flush=True)
print('ATTRIB_END')

"""Summarize only synthetic client timing, worker elapsed time, and diagnostic launch boundaries."""
from pathlib import Path
from collections import defaultdict, Counter
import json
import sys
import math
import statistics

root = Path(sys.argv[1])
data = defaultdict(list)
roles = ('main', 'background', 'long', 'short')
for path in sorted(root.glob("*_mix.txt")):
    arm = path.name.split("_")[0]
    lines = path.read_text().splitlines()
    assert len(lines) == 13 and lines[-1] == "MIX_OK", arm
    records = [r['data'] for r in map(json.loads, (root / f'{arm}_mix_requests.jsonl').open())
               if r['event'] == 'request_end' and r['data'].get('phase') == 'worker']
    assert len(records) == 49 and all(r['finish']=='length' for r in records)
    trace = [line.split() for line in (root / f'{arm}_server.log').open() if line.startswith(('TRACE ', 'EMIT '))]
    pf = [row for row in trace if row[0] == 'TRACE' and int(row[6])]
    emits = [row for row in trace if row[0] == 'EMIT']
    print(arm, 'complete', len(records), 'merged rounds', sum(x['merged'][0] for x in records),
          'prefills tracked', len(pf), 'emits tracked', len(emits))
    for line in lines[:-1]:
        rec = json.loads(line)
        skew = int(rec['skew'] * 1000)
        data[arm[0], skew].append(rec)
        short = rec["roles"][-1]
        if not trace:
            continue
        start, end = short["first_us"], short["second_us"]
        launches = [row for row in pf if int(row[2]) >= short['origin_us']-400000 and int(row[1]) <= end]
        launch_ms = sum(max(0, min(end, int(row[2]))-max(start, int(row[1]))) for row in launches if row[4]=='B') / 1000
        emit = min((abs(start-int(row[1])) for row in emits), default=None)
        print(arm, rec['trial'], 'skew', skew, 'short ttft/gap12/overlap/nearest_emit_ms',
              *(round(x,3) for x in (short['ttft_ms'], (end-start)/1000, launch_ms, emit/1000)))
        for row in launches:
            _, t0, t1, ident, cls, prompt, before, after, waiting, vi, vb, emitted = row
            print(' ', cls, 'size', prompt, 'rows', int(before)-int(after), 'heads', waiting,
                  'vt(I-B)', round(float(vi)-float(vb), 2), 'offsets_ms', (int(t0)-start)/1000, (int(t1)-start)/1000, 'emitted', emitted)


def q(xs, p=.95):
    return round(sorted(xs)[math.ceil(len(xs)*p)-1], 3)


for (arm, skew), rows in sorted(data.items()):
    assert len(rows) == 8
    print(arm, 'skew_ms', skew, 'total_s', round(sum(x['elapsed_s'] for x in rows),3))
    for i, role in enumerate(roles):
        records = [x['roles'][i] for x in rows]
        gaps = [v for x in records for v in x['gaps']]
        ttft = [x['ttft_ms'] for x in records]
        print(' ', role, 'ttft95', q(ttft), 'gap95', q(gaps), 'gap_max', q(gaps,1), 'silent_max', q(ttft+gaps,1),
              'gap12_median',round(statistics.median(x['gaps'][0] for x in records),3),
              'finish95', q([x['finish_ms'] for x in records]))

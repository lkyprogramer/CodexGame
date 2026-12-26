"""Produce one numeric summary per task. Run only on the benchmark host."""
import json, sys
from pathlib import Path

base, p1, candidate, frozen = (Path(x) for x in sys.argv[1:])
tasks = {r["task"]: r["tier"] for r in json.loads(frozen.read_text())["tasks"]}
out = {task: {"tier": tier} for task, tier in tasks.items()}
for label, path, n in (("v1", base, 5), ("p1", p1, 3), ("p23", candidate, 3)):
    rows = list(map(json.loads, path.open()))
    assert len(rows) == n * 55 and {r["task"] for r in rows} == set(tasks)
    for task in tasks:
        part = [x for x in rows if x["task"] == task]
        assert sorted(x["rep"] for x in part) == list(range(1, n + 1))
        fields = "ok timeout wall_s model_s tool_s out out_think in_new requests".split()
        out[task][label] = {"n": n, **{k: round(sum(x[k] or 0 for x in part), 3) for k in fields}}
print(json.dumps(out, indent=1, sort_keys=True))

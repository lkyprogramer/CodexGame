"""Report every attempt. Resample paired tasks separately for each reference."""
import json
from pathlib import Path
from random import Random

rows = list(json.loads(Path(__file__).with_name("by-task.json").read_text()).values())


def metrics(sample, label):
    def total(key):
        return sum(x[label][key] for x in sample)

    n, solved = total("n"), total("ok")
    return [100 * solved / n, *(total(k) / solved for k in ("wall_s", "model_s", "tool_s", "out_think"))]


def difference(sample, baseline):
    a, b = (metrics(sample, label) for label in (baseline, "p23"))
    return [b[0] - a[0], *(100 * (y / x - 1) for x, y in zip(a[1:], b[1:]))]


for label in ("v1", "p1", "p23"):
    print(label, "solved", sum(x[label]["ok"] for x in rows), "timeouts", sum(x[label]["timeout"] for x in rows),
          "absolute metrics", [round(n, 3) for n in metrics(rows, label)])
for baseline in ("v1", "p1"):
    print("vs", baseline, "Pass rate (pp), wall/model/tool/think per solved task (%)")
    for tier in ("all", "A", "B", "C", "P"):
        sub = [x for x in rows if tier == "all" or x["tier"] == tier]
        print(tier, [round(n, 3) for n in difference(sub, baseline)])
    rng = Random(1)
    samples = [difference(rng.choices(rows, k=len(rows)), baseline) for _ in range(10000)]
    print("Paired task bootstrap, 95% descriptive ranges")
    for k, col in zip(("pass_pp", "wall_pct", "model_pct", "tool_pct", "think_pct"), zip(*samples)):
        s = sorted(col)
        print(k, round(s[250], 3), round(s[9750], 3))

"""Recompute tb1 model-time ratios from per-task aggregates, including private tasks without request data."""
import json
from pathlib import Path
import random

rows = json.loads(Path(__file__).with_name("times.json").read_text())
tasks = sorted(rows)
assert len(tasks) == 54 and sum(r["n"] for r in rows.values()) == 776


def compare(a, b):
    def times(arms):
        return {k: sum(rows[k][arm] for arm in arms) / len(arms) for k in tasks}

    x, y = times(a), times(b)

    def ratio(keys):
        return sum(y[k] for k in keys) / sum(x[k] for k in keys)

    rng = random.Random(1)
    boot = sorted(ratio([rng.choice(tasks) for _ in tasks]) for _ in range(10000))
    print(a, b, "%.4f [%.4f, %.4f]" % (ratio(tasks), boot[250], boot[9750]))


compare(["1.A"], ["4.A"])
compare(["2.B"], ["3.B"])
compare(["1.A", "4.A"], ["2.B", "3.B"])

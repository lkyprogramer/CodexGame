#!/usr/bin/env python3
"""Q1 cell selection and item build (v3.0.450; the rule is fixed before the Q0b calibration is read).

usage: q1_cells.py <q0b dir> <out dir>
For each setting (nothink: the Q0b nothink run; low: the Q0b low run) and each task (F1.perm, F1.reg, F2, F3): the calibrated
depths whose pass rate is within [0.30, 0.70]; if none, the one closest to 0.50. At most two depths per task: those closest to
0.50, ties to the deeper. Items: held-out seeds 100000-100024 for every chosen cell, plus NEG at the same seeds (negative
control). Writes <out>/items_<setting>.jsonl and <out>/cells.txt (the table, the choice and the items' sha256).
The direct setting (answer only, capability diagnostics; no calibration, every cell): F1.perm and F1.reg at 4, 6, 8, 12, 16,
F3 at 1, 2, 3, 4, F2c.chain / F2c.last / F2c.indep at 2, 3, 4 and NEG, held-out seeds 100000-100049 -> items_direct.jsonl.
"""
import hashlib, json, os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import evalset  # noqa: E402

TASKS = ("F1.perm", "F1.reg", "F2", "F3")
SEEDS = range(100000, 100025)
DIRECT_SEEDS = range(100000, 100050)
DIRECT = (("F1.perm", (4, 6, 8, 12, 16)), ("F1.reg", (4, 6, 8, 12, 16)), ("F3", (1, 2, 3, 4)), ("F2c.chain", (2, 3, 4)),
          ("F2c.last", (2, 3, 4)), ("F2c.indep", (2, 3, 4)), ("NEG", (1,)))


def rates(path):
    cell = {}
    for line in open(path, encoding="utf-8"):
        r = json.loads(line)
        c = cell.setdefault((r["task"], r["depth"]), [0, 0])
        c[0] += r["grade"] == "pass"
        c[1] += 1
    return {k: v[0] / v[1] for k, v in cell.items()}


def choose(rt, task):
    ds = sorted(d for (t, d) in rt if t == task)
    if not ds:
        return []
    inside = [d for d in ds if 0.30 <= rt[(task, d)] <= 0.70]
    pool = inside or ds
    pool.sort(key=lambda d: (round(abs(rt[(task, d)] - 0.50), 6), -d))  # rounded: 0.7 - 0.5 must tie with 0.5 - 0.3
    return sorted(pool[:2] if inside else pool[:1])


def main(argv):
    if len(argv) != 2:
        raise SystemExit(__doc__)
    q0b, out = argv
    os.makedirs(out, exist_ok=True)
    lines = []
    for setting in ("nothink", "low"):
        rt = rates(os.path.join(q0b, setting + ".jsonl"))
        items = []
        for task in TASKS:
            ch = choose(rt, task)
            lines.append("%s %s: %s -> %s" % (setting, task, " ".join("%d:%.2f" % (d, rt[(task, d)]) for d in sorted(d for (t, d) in rt if t == task)), ch))
            for d in ch:
                items += [evalset.GENERATORS[task](s, d) for s in SEEDS]
        items += [evalset.GENERATORS["NEG"](s, 1) for s in SEEDS]
        p = os.path.join(out, "items_%s.jsonl" % setting)
        with open(p, "w", encoding="utf-8") as f:
            for it in items:
                f.write(json.dumps(it, ensure_ascii=False) + "\n")
        lines.append("%s: %d items, sha256 %s" % (setting, len(items), hashlib.sha256(open(p, "rb").read()).hexdigest()))
    items = []
    for task, ds in DIRECT:
        for d in ds:
            items += [evalset.GENERATORS[task](s, d) for s in DIRECT_SEEDS]
    p = os.path.join(out, "items_direct.jsonl")
    with open(p, "w", encoding="utf-8") as f:
        for it in items:
            f.write(json.dumps(it, ensure_ascii=False) + "\n")
    lines.append("direct: %d items, sha256 %s" % (len(items), hashlib.sha256(open(p, "rb").read()).hexdigest()))
    with open(os.path.join(out, "cells.txt"), "w") as f:
        f.write("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main(sys.argv[1:])

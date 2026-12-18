#!/usr/bin/env python3
"""K22-N1 step 0 (k22n_s0_contract.json; exploration, the decision is G2): GPU time of one eager nsys trace per kernel and
per prefill GEMM family, keyed "<weight type> <kernel>": mma / mma2 read int8 activations (ASTRAL_MMA_INT8=1), mma3 / mma4
read the f16 plane, mma4i (K22-N1 step 1) the int8 planes; the split-K helpers are one family. usage: k22n_s0.py TRACE.sqlite > summary.json"""
import json
import re
import sqlite3
import sys

GEMM = re.compile(r"gemm_(q8_0|nvfp4)_(mma\d?i?)(_situ)?$")
SPLIT = ("astral_sum_splits_f32", "astral_zero_f32")


def family(name):
    m = GEMM.search(name)
    if m:
        return f"{m[1]} {m[2]}{m[3] or ''}"
    return "split-k helpers" if name in SPLIT else None


def summary(db):
    con = sqlite3.connect(db)
    rows = con.execute("SELECT s.value, k.end - k.start FROM CUPTI_ACTIVITY_KIND_KERNEL k "
                       "JOIN StringIds s ON k.shortName = s.id").fetchall()
    con.close()
    by_name, fams = {}, {}
    for name, ns in rows:
        by_name[name] = by_name.get(name, 0) + ns
        f = family(name)
        if f:
            c, t = fams.get(f, (0, 0))
            fams[f] = (c + 1, t + ns)
    total = sum(by_name.values())
    return {
        "kernel_ms": round(total / 1e6, 1),
        "launches": len(rows),
        "top": [[n, round(t / 1e6, 1)] for n, t in sorted(by_name.items(), key=lambda x: -x[1])[:12]],
        "families": {k: [c, round(t / 1e6, 1), round(100 * t / total, 2) if total else 0.0]
                     for k, (c, t) in sorted(fams.items(), key=lambda x: -x[1][1])},
    }


if __name__ == "__main__":
    json.dump(summary(sys.argv[1]), sys.stdout, indent=1)
    print()

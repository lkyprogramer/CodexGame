#!/usr/bin/env python3
"""K22-E exploration (k22e_contract.json "exploration"; not a verdict): GPU time of one eager nsys trace per kernel and,
for the Q8_0 GEMMs and their split-K helpers, per launch grid (mma3: grid x = N / 64, y = 64-token items, z = K splits;
mma4: x = N / 128, y = 128-token items). usage: k22e_s0.py TRACE.sqlite > summary.json"""
import json
import sqlite3
import sys


def summary(db):
    con = sqlite3.connect(db)
    rows = con.execute("SELECT s.value, k.gridX, k.gridY, k.gridZ, k.end - k.start FROM CUPTI_ACTIVITY_KIND_KERNEL k "
                       "JOIN StringIds s ON k.shortName = s.id").fetchall()
    con.close()
    by_name, by_grid = {}, {}
    for name, gx, gy, gz, ns in rows:
        by_name[name] = by_name.get(name, 0) + ns
        if "gemm_q8_0_mma" in name or name in ("astral_sum_splits_f32", "astral_zero_f32"):
            key = f"{name} {gx}x{gy}x{gz}"
            c, t = by_grid.get(key, (0, 0))
            by_grid[key] = (c + 1, t + ns)
    return {
        "kernel_ms": round(sum(by_name.values()) / 1e6, 1),
        "launches": len(rows),
        "top": [[n, round(t / 1e6, 1)] for n, t in sorted(by_name.items(), key=lambda x: -x[1])[:12]],
        "q8_grids": {k: [c, round(t / 1e6, 2)] for k, (c, t) in sorted(by_grid.items(), key=lambda x: -x[1][1])},
    }


if __name__ == "__main__":
    json.dump(summary(sys.argv[1]), sys.stdout, indent=1)
    print()

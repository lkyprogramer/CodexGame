#!/usr/bin/env python3
"""K22-N2 step 0 verdict (k22n2_contract.json) from an n2_s0.sh run directory: per kernel the best TFLOP/s of the 5
repetitions of each run, then the median over the 3 runs. GO: f16acc >= 1.8x and f16flush >= 1.6x f32acc. INVALID: a
run missing or failed, a kernel without 5 repetitions, or int8 below 3x f32acc (the method does not reach the tensor
pipe). Otherwise NO_BENEFIT. usage: n2_s0_sum.py RUN_DIR. Exit 0 for GO / NO_BENEFIT, 1 for INVALID."""
import re
import statistics
import sys
from pathlib import Path

LINE = re.compile(r"^kernel (f32acc|f16acc|f16flush|int8) rep (\d+) ms ([0-9.]+) tflops ([0-9.]+)$")
KERNELS, RUNS, REPS = ("f32acc", "f16acc", "f16flush", "int8"), 3, 5
GO_F16, GO_FLUSH, MIN_INT8 = 1.8, 1.6, 3.0


def verdict(o):
    o = Path(o)
    bad, best = [], {k: [] for k in KERNELS}
    status = (o / "STATUS").read_text().splitlines() if (o / "STATUS").is_file() else []
    for i in range(1, RUNS + 1):
        if f"run {i} rc=0" not in status:
            bad.append(f"run {i} missing or failed")
            continue
        reps = {k: [] for k in KERNELS}
        for line in (o / f"run_{i}.txt").read_text().splitlines():
            m = LINE.match(line.strip())
            if m:
                reps[m.group(1)].append(float(m.group(4)))
        for k in KERNELS:
            if len(reps[k]) != REPS:
                bad.append(f"run {i} {k}: {len(reps[k])} repetitions")
            elif reps[k]:
                best[k].append(max(reps[k]))
    if bad:
        print("\n".join(["INVALID: " + b for b in bad] + ["K22-N2 step 0 verdict: INVALID"]))
        return 1
    med = {k: statistics.median(v) for k, v in best.items()}
    r = {k: med[k] / med["f32acc"] for k in KERNELS}
    out = [f"{k}: median of best {med[k]:.1f} TFLOP/s ({r[k]:.2f}x f32acc), runs " + ", ".join(f"{v:.1f}" for v in best[k]) for k in KERNELS]
    if r["int8"] < MIN_INT8:
        v = "INVALID"
        out.append(f"int8 at {r['int8']:.2f}x f32acc, below {MIN_INT8}x: the method does not measure the tensor pipe")
    else:
        v = "GO" if r["f16acc"] >= GO_F16 and r["f16flush"] >= GO_FLUSH else "NO_BENEFIT"
    out.append(f"K22-N2 step 0 verdict: {v}")
    print("\n".join(out))
    return 0 if v in ("GO", "NO_BENEFIT") else 1


if __name__ == "__main__":
    sys.exit(verdict(sys.argv[1]))

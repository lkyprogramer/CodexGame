#!/usr/bin/env python3
# v3.0.478: summary of ncu --csv --page details exports (one row per profiled kernel). Ran as scratch/v1/ncu_sum.py.
import csv, sys, collections, re
for f in sys.argv[1:]:
    txt = open(f).read(); i0 = txt.find('"ID"')
    rows = list(csv.reader(txt[i0:].splitlines(True))) if i0 >= 0 else []
    if not rows: print(f, "empty"); continue
    h = rows[0]; ix = {n: i for i, n in enumerate(h)}
    K = collections.OrderedDict()
    for r in rows[1:]:
        if len(r) < 15: continue
        key = (r[ix["ID"]], r[ix["Kernel Name"]][:22], r[ix["Grid Size"]])
        K.setdefault(key, {})[r[ix["Metric Name"]]] = r[ix["Metric Value"]]
    print("==", f)
    want = ["Duration", "DRAM Throughput", "L1/TEX Cache Throughput", "L2 Cache Throughput", "L2 Hit Rate", "Achieved Active Warps Per SM", "Theoretical Active Warps per SM", "Eligible Warps Per Scheduler", "Warp Cycles Per Issued Instruction", "Compute (SM) Throughput"]
    print("%-34s" % "kernel" + "".join("%11s" % w[:10] for w in want))
    for (i, n, gs), m in K.items():
        print("%-34s" % (n + " " + gs) + "".join("%11s" % m.get(w, "-")[:10] for w in want))
    if len(K) and "Stall" in " ".join(list(K.values())[0].keys()):
        pass

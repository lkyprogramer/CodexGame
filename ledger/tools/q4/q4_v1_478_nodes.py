#!/usr/bin/env python3
# v3.0.478 (ran as scratch/dig/q4_nodes.py): per-node GEMV / HC-mix times of a q4_dig475_ktrace.cpp trace for given graph ids.
# per-node mean duration for selected graphs of a ktrace trace; groups q6/bf16 GEMV nodes by (name, grid, previous kernel)
import sys, collections, json, subprocess
path, gids = sys.argv[1], [int(x) for x in sys.argv[2].split(",")]
G = collections.defaultdict(list)
for line in open(path):
    if line.startswith("#"): continue
    p = line.rstrip("\n").split(" ", 13)
    if len(p) < 14: continue
    g = int(p[3])
    if g in gids: G[g].append((int(p[0]), int(p[1]), int(p[4]), p[13], (int(p[5]), int(p[6])), int(p[8])))
names = sorted(set(k[3] for ks in G.values() for k in ks))
dem = subprocess.run(["c++filt"], input="\n".join(names), capture_output=True, text=True).stdout.split("\n")
D = {n: d.split("(")[0].replace("astral_", "") for n, d in zip(names, dem)}
for g in gids:
    ks = sorted(G[g]); per = collections.defaultdict(list); info = {}
    for s, e, node, n, grid, blk in ks: per[node].append(e - s); info[node] = (D[n], grid, blk)
    order = sorted(per, key=lambda nd: min(k[0] for k in ks if k[2] == nd) if False else nd)
    # node ids follow graph construction order
    nodes = sorted(per)
    grp = collections.OrderedDict()
    for i, nd in enumerate(nodes):
        nm, grid, blk = info[nd]
        if not any(x in nm for x in ("gemv_q6", "gemv_bf16", "hc_mix")): continue
        prev = info[nodes[i-1]][0] if i else "-"
        v = sorted(per[nd]); m = sum(v[2:-2]) / max(1, len(v) - 4) / 1e3
        key = "%s g%dx%d b%d after %s" % (nm, grid[0], grid[1], blk, prev)
        a = grp.setdefault(key, [0, 0.0]); a[0] += 1; a[1] += m
    print("graph", g, "nodes", len(nodes))
    for k, (c, t) in sorted(grp.items(), key=lambda x: -x[1][1]): print("  %-90s n %3d  mean %6.2f us  sum %7.1f" % (k, c, t / c, t))

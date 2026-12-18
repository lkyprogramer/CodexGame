#!/usr/bin/env python3
"""v3.0.477: map the CUDA graphs of a qwen4-prof run traced with q4_dig475_ktrace.cpp to its phases.

Usage: python3 -I q4_verify477_phases.py <trace.txt> <phase,phase,..> <out.json>
qwen4-prof idles --gap-ms before every phase, so the trace splits at idle gaps longer than 150 ms into one segment per phase,
in the given order (prefill, decode, propose, warm, verify_k.., commit). Per segment: kernels, busy time (union of kernel
intervals), the graphs replayed in it. Per graph: its replays per segment, nodes per replay and the segment holding most of
its kernels (the label the aggregation uses). For the propose segment (eager draft kernels), summed kernel time by name."""
import collections, json, sys
path, names, out = sys.argv[1], sys.argv[2].split(","), sys.argv[3]
K = []
for line in open(path):
    if line.startswith("#"): continue
    p = line.rstrip("\n").split(" ", 13)
    if len(p) < 14: continue
    K.append((int(p[0]), int(p[1]), int(p[3]), int(p[4]), p[13]))
K.sort()
segs, cur = [], [K[0]]
end = K[0][1]
for k in K[1:]:
    if k[0] - end > 150_000_000:
        segs.append(cur); cur = []
    cur.append(k); end = max(end, k[1])
segs.append(cur)
print("segments", len(segs), "expected", len(names))
if len(segs) != len(names):
    for i, s in enumerate(segs): print(i, len(s), (s[-1][1] - s[0][0]) / 1e6, "ms")
    sys.exit(1)
res = {"segments": [], "graphs": {}}
gseg = collections.defaultdict(collections.Counter)
for name, s in zip(names, segs):
    busy, a, b = 0, None, None
    for k in s:
        if a is None or k[0] > b:
            if a is not None: busy += b - a
            a, b = k[0], k[1]
        else: b = max(b, k[1])
    busy += b - a
    gc = collections.Counter(k[2] for k in s if k[2])
    for g, n in gc.items(): gseg[g][name] += n
    row = {"phase": name, "kernels": len(s), "span_ms": (s[-1][1] - s[0][0]) / 1e6, "busy_ms": busy / 1e6, "eager_kernels": sum(1 for k in s if not k[2]), "graphs": dict(gc)}
    if name == "propose":
        t = collections.Counter()
        for k in s: t[k[4]] += k[1] - k[0]
        row["top_kernels_ms"] = {n: v / 1e6 for n, v in t.most_common(12)}
    res["segments"].append(row)
    print(name, "kernels", len(s), "span %.2f ms busy %.2f ms" % (row["span_ms"], row["busy_ms"]), "eager", row["eager_kernels"], "graphs", dict(gc.most_common(4)))
for g, c in gseg.items():
    ks = [k for k in K if k[2] == g]
    first = collections.Counter(k[3] for k in ks).most_common(1)[0][1]
    res["graphs"][str(g)] = {"label": c.most_common(1)[0][0], "per_phase_kernels": dict(c), "replays": first, "nodes": len(ks) / first}
    print("graph", g, res["graphs"][str(g)])
json.dump(res, open(out, "w"), indent=1)

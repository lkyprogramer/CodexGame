#!/usr/bin/env python3
"""v3.0.475: aggregate a q4_dig475_ktrace.cpp trace (one line per kernel) for one decode graph.

Usage: python3 -I q4_dig475_ktrace_agg.py <trace.txt> auto|graph:<id>|lastseg [out.json]
auto: the graph replayed at least 200 times with the most nodes (our engine: one graph per step); lastseg: the last
activity segment (NInfer: the second, prompt-cached request; four graphs per step, replays split at the first node of
the most frequent graph). Drops the first and last two replays. Per kernel name and grid: microseconds per replay summed
(us), and the wall share (wall): each elementary interval split evenly among the non-read-ahead kernels running in it,
so the wall shares add up to the busy time outside intervals where only the read-ahead lanes run (ra_only_us)."""
import sys, collections, subprocess, json
path, mode = sys.argv[1], (sys.argv[2] if len(sys.argv) > 2 else "auto")
K = []
for line in open(path):
    if line.startswith("#"): continue
    p = line.rstrip("\n").split(" ", 13)
    if len(p) < 14: continue
    K.append((int(p[0]), int(p[1]), int(p[2]), int(p[3]), int(p[4]), p[13], (int(p[5]), int(p[6]), int(p[7])), (int(p[8]), int(p[9]), int(p[10]))))
K.sort()
uniq = sorted(set(k[5] for k in K))
dem = subprocess.run(["c++filt"], input="\n".join(uniq), capture_output=True, text=True).stdout.split("\n")
import re
def short(d):
    d = d.replace("(anonymous namespace)::", "")
    depth = 0; cut = len(d)
    for i in range(len(d) - 1, -1, -1):
        ch = d[i]
        if ch == ")": depth += 1
        elif ch == "(":
            depth -= 1
            if depth == 0: cut = i; break
    return d[:cut]
D = {u: (short(d) if d else u) for u, d in zip(uniq, dem)}
graphs = collections.defaultdict(list)
for k in K: graphs[k[3]].append(k)
print("kernels", len(K), "graphs", len(graphs))
info = []
for gid, ks in graphs.items():
    if gid == 0: continue
    c = collections.Counter(k[4] for k in ks); reps = c.most_common(1)[0][1]
    info.append((gid, reps, len(ks) / reps))
info.sort(key=lambda x: -x[1] * x[2])
for gid, reps, n in info[:8]: print("graph %d: replays %d, nodes/replay %.1f" % (gid, reps, n))
if mode == "auto": sel = graphs[next(g for g, r, n in info if r >= 200)]
elif mode.startswith("graph:"): sel = graphs[int(mode[6:])]
elif mode == "lastseg":
    segs, cur = [], [K[0]]
    for k in K[1:]:
        if k[0] - max(x[1] for x in cur[-50:]) > 200e6: segs.append(cur); cur = [k]
        else: cur.append(k)
    segs.append(cur); sel = segs[-1]
    print("segments", [len(s) for s in segs])
sel.sort()
if mode == "lastseg":
    gc = collections.Counter(k[3] for k in sel); print("graphs in segment", gc.most_common(6))
    # replays: split at the start of the most frequent graph's first node
    gmain = gc.most_common(1)[0][0]; firsts = [k for k in sel if k[3] == gmain]
    first_node = firsts[0][4]
else:
    first_node = sel[0][4]
starts = [i for i, k in enumerate(sel) if k[4] == first_node and (mode != "lastseg" or k[3] == gmain)]
reps = []
for a, b in zip(starts, starts[1:] + [len(sel)]): reps.append(sel[a:b])
reps = reps[2:-2] if len(reps) > 10 else reps
R = len(reps)
span = busy = ksum = 0.0; gaps = collections.Counter()
for r in reps:
    iv = sorted((k[0], k[1]) for k in r)
    s0, e0 = iv[0][0], max(e for _, e in iv); span += (e0 - s0) / 1e3
    cs, ce, b = iv[0][0], iv[0][1], 0
    for s, e in iv[1:]:
        if s > ce:
            b += ce - cs; g = (s - ce) / 1e3
            gaps["<1us" if g < 1 else "1-3us" if g < 3 else "3-10us" if g < 10 else ">10us"] += g
            cs, ce = s, e
        else: ce = max(ce, e)
    b += ce - cs; busy += b / 1e3; ksum += sum(k[1] - k[0] for k in r) / 1e3
print("replays used %d: kernels/replay %.1f, span %.1f us, busy(union) %.1f us, idle %.1f us, kernel-sum %.1f us, idle by gap size %s" % (R, sum(len(r) for r in reps) / R, span / R, busy / R, (span - busy) / R, ksum / R, {k: round(v / R, 1) for k, v in gaps.items()}))
agg = collections.defaultdict(lambda: [0, 0.0, None, None])
for r in reps:
    for k in r:
        a = agg[D[k[5]] + " @" + "x".join(map(str, k[6]))]; a[0] += 1; a[1] += (k[1] - k[0]) / 1e3; a[2] = k[6]; a[3] = k[7]
share = collections.Counter(); ra_only = 0.0; idle = 0.0; streams = collections.Counter()
for r in reps:
    ev = []
    for idx, k in enumerate(r):
        streams[k[2]] += 1
        if "read_ahead" in D[k[5]]: ev.append((k[0], 1, -1)); ev.append((k[1], 0, -1))
        else: ev.append((k[0], 1, idx)); ev.append((k[1], 0, idx))
    ev.sort()
    act = set(); ra = 0; last = ev[0][0]
    for t, typ, idx in ev:
        dt = (t - last) / 1e3
        if dt > 0:
            if act:
                for i in act: share[D[r[i][5]] + " @" + "x".join(map(str, r[i][6]))] += dt / len(act)
            elif ra > 0: ra_only += dt
            else: idle += dt
        last = t
        if idx < 0: ra += 1 if typ == 1 else -1
        elif typ == 1: act.add(idx)
        else: act.discard(idx)
print("wall share: ra-only %.1f us, idle %.1f us per replay; streams %s" % (ra_only / R, idle / R, dict(streams.most_common(8))))
out = []
for n, (c, t, gr, bl) in sorted(agg.items(), key=lambda x: -x[1][1]):
    out.append({"name": n, "us": round(t / R, 2), "wall": round(share[n] / R, 2), "calls": round(c / R, 2), "grid": gr, "block": bl})
for o in out[:60]: print("%8.2f us %6.2f calls  grid %-14s block %-12s %s" % (o["us"], o["calls"], o["grid"], o["block"], o["name"][:160]))
json.dump({"ra_only_us": ra_only / R, "idle_us": idle / R, "replays": R, "span_us": span / R, "busy_us": busy / R, "ksum_us": ksum / R, "kernels": out}, open(sys.argv[3] if len(sys.argv) > 3 else path + ".json", "w"), indent=1)

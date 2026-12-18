#!/usr/bin/env python3
"""T53 host-side timeline from an nsys sqlite export (CUDA API trace).
prefill: one-off prefill graphs (capture, instantiate, launch, sync, destroy per graph; the kernel span
         when the export has kernels). A graph that is not destroyed and synchronised before the next
         capture starts is kept (decode, verify), and is not counted.
steps:   launches of kept graphs: period, launch call, wait for the graph (the first synchronisation after
         the launch), and the host time from the end of that wait to the next launch. Launch call + host
         is what the host side shows; graph start and wake-up latency are inside the wait, so it is not
         a strict bound on the GPU's idle time.
head:    share of the draft LM head in a speculative round (needs kernels): the last of the round's
         201,024-row head products is the draft's, the first is verification's.
usage: t53_api.py {prefill|steps|head} SQLITE"""
import collections
from pathlib import Path
import sqlite3
import statistics as st
import sys


def load(f):
    db = sqlite3.connect(Path(f).resolve().as_uri() + "?mode=ro", uri=True)
    tabs = {r[0] for r in db.execute("select name from sqlite_master where type='table'")}
    rt = [(n.split("_v")[0], s, e, c) for n, s, e, c in db.execute(
        "select s.value, r.start, r.end, r.correlationId from CUPTI_ACTIVITY_KIND_RUNTIME r join StringIds s on r.nameId = s.id order by r.start")]
    k = collections.defaultdict(list)
    if "CUPTI_ACTIVITY_KIND_KERNEL" in tabs:
        for n, s, e, c, g in db.execute("select s.value, k.start, k.end, k.correlationId, k.gridX from CUPTI_ACTIVITY_KIND_KERNEL k "
                                        "join StringIds s on k.shortName = s.id order by k.start"):
            k[c].append((n, s, e, g))
    return rt, k


def graphs(rt):
    """(one-off graphs, number of kept graphs): API spans between one BeginCapture and the next."""
    starts = [i for i, r in enumerate(rt) if r[0] == "cuStreamBeginCapture"] + [len(rt)]
    out, kept = [], 0
    for a, b in zip(starts, starts[1:]):
        ev = collections.defaultdict(list)
        for r in rt[a:b]:
            ev[r[0]].append(r)
        launch = ev["cuGraphLaunch"][:1]
        sync = [r for r in ev["cuStreamSynchronize"] if launch and r[1] >= launch[0][2]][:1]
        if len(ev["cuGraphLaunch"]) != 1 or not sync or not ev["cuGraphExecDestroy"]:
            kept += 1
            continue
        d = lambda n: sum(r[2] - r[1] for r in ev[n]) / 1e6
        out.append(dict(begin=rt[a][1], end=max(sync[0][2], ev["cuGraphExecDestroy"][0][2]), cid=launch[0][3],
                        capture=(ev["cuStreamEndCapture"][0][2] - rt[a][1]) / 1e6, instantiate=d("cuGraphInstantiateWithFlags"),
                        launch=d("cuGraphLaunch"), sync=(sync[0][2] - sync[0][1]) / 1e6, destroy=d("cuGraphExecDestroy") + d("cuGraphDestroy")))
    return out, kept


def prefill(rt, k):
    gs, kept = graphs(rt)
    if not gs:
        raise ValueError("trace has no completed one-off prefill graph")
    kinds = collections.defaultdict(list)
    for g in gs:
        ks = k.get(g["cid"], [])
        g["gpu"] = (max(x[2] for x in ks) - min(x[1] for x in ks)) / 1e6 if ks else float("nan")
        kinds["no kernel data" if not ks else "target" if any(x[0].startswith("astral_ink_attn_prefill") for x in ks) else "draft import"].append(g)
    print("one-off graphs %d, kept graphs %d" % (len(gs), kept))
    for kind, v in kinds.items():
        print("%s: %d graphs" % (kind, len(v)))
        for q in ("capture", "instantiate", "launch", "sync", "destroy", "gpu"):
            x = [g[q] for g in v]
            print("  %-12s median %8.3f ms  min %8.3f  max %8.3f  sum %9.2f" % (q, st.median(x), min(x), max(x), sum(x)))
        own = sum(g["capture"] + g["instantiate"] + g["destroy"] for g in v)
        wall = sum((g["end"] - g["begin"]) / 1e6 for g in v)
        print("  capture + instantiate + destroy %.1f ms of %.1f ms begin-to-end (%.2f%%)" % (own, wall, 100 * own / wall))


def steps(rt, _):
    L = [i for i, r in enumerate(rt) if r[0] == "cuGraphLaunch"]
    per, call, wait, between = [], [], [], []
    for a, b in zip(L, L[1:]):
        if any(r[0] == "cuStreamBeginCapture" for r in rt[a:b]):
            continue                                     # a capture in between: prefill or warm-up
        s = [r for r in rt[a + 1:b] if r[0] == "cuStreamSynchronize"]
        if not s:
            continue
        per.append((rt[b][1] - rt[a][1]) / 1e3); call.append((rt[a][2] - rt[a][1]) / 1e3)
        wait.append((s[0][2] - rt[a][2]) / 1e3); between.append((rt[b][1] - s[0][2]) / 1e3)
        seq = [r[0] for r in rt[a:b]]
    print("steps %d, calls in the last one: %s" % (len(per), " ".join(seq)))
    idle = [c + h for c, h in zip(call, between)]
    for n, x in (("period", per), ("launch call", call), ("wait for the graph", wait), ("host until next launch", between), ("launch call + host", idle)):
        print("  %-26s median %9.1f us  p10 %9.1f  p90 %9.1f" % (n, st.median(x), sorted(x)[len(x) // 10], sorted(x)[len(x) * 9 // 10]))


def head(rt, k):
    n, v, d, tot = 0, 0.0, 0.0, 0.0
    for ks in k.values():
        h = [x for x in ks if x[0].startswith("astral_gemv_q8_0") and x[3] == 25128]
        if len(h) < 2 or any(x[0].startswith("astral_ink_attn_prefill") for x in ks) or not any(x[0].startswith("astral_df2") for x in ks):
            continue
        n += 1; v += h[0][2] - h[0][1]; d += h[-1][2] - h[-1][1]; tot += sum(x[2] - x[1] for x in ks)
        if len(h) != 2:
            print("  round with %d head products" % len(h))
    print("rounds %d: kernel time %.1f us, verify head %.1f us (%.2f%%), draft head %.1f us (%.2f%%)" % (n, tot / n / 1e3, v / n / 1e3, 100 * v / tot, d / n / 1e3, 100 * d / tot))


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in ("prefill", "steps", "head"):
        sys.exit(__doc__)
    try:
        globals()[sys.argv[1]](*load(sys.argv[2]))
    except (OSError, sqlite3.Error, ValueError) as exc:
        sys.exit(str(exc))

#!/usr/bin/env python3
"""T53/K23: kernel gap histogram for a single plain-decode CUDA Graph trace.

Capture with Nsight Systems --trace=cuda --cuda-graph-trace=node, then export to SQLite.
Use one request with graphs enabled, including prefill (or declare --decode-only).
Group graph-node kernels by the launch correlation and process/device/context, not by graph
definition or node ID (both are reused on replay). Require 48 split-attention kernels per
decode replay on one stream; never guess replay boundaries from row counts or idle times.
Discard the first two complete decode replays. Memcpy and memset nodes of the same launch are
operations of the replay, not idle time; a pair that has one in between is not adjacent.
Only in-replay gaps enter the K23 ranking; cross-replay gaps are diagnostic and can include CPU
work and other CUDA operations.
The ranking measures gaps alone, and gaps alone are not an upper bound of fusion: a kernel's CUPTI
duration contains its own launch and drain, which fusing it away also removes. The per-kernel
table (count, minimum, median) goes with the cost of an empty kernel measured without a profiler
(T53 step 5, not written yet): bound = removed kernels x that cost + the gaps removed.
"""
import argparse
import collections
import contextlib
import json
from pathlib import Path
import sqlite3
import statistics
import sys
from typing import NamedTuple

PREFILL = ("astral_ink_attn_prefill", "astral_ink_attn_prefill_kv8")
STEP = "astral_ink_attn_split"
BUCKETS = (0.25, 0.5, 1.0, 2.0, 4.0)
WARMUP = 2


class Kernel(NamedTuple):
    name: str
    start: int
    end: int
    pid: int
    device: int
    context: int
    stream: int
    launch: int
    node: int
    copy: bool = False

    def scope(self):
        return self.pid, self.device, self.context, self.stream


def load(path):
    columns = ("globalPid", "deviceId", "contextId", "streamId", "correlationId", "graphNodeId")
    with contextlib.closing(sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)) as db:
        got = {r[1] for r in db.execute("PRAGMA table_info(CUPTI_ACTIVITY_KIND_KERNEL)")}
        missing = set(columns) - got
        if missing:
            raise ValueError("missing kernel replay columns: " + ", ".join(sorted(missing))
                             + "; capture with --cuda-graph-trace=node")
        fields = ", ".join("k." + c for c in columns)
        rows = [Kernel(*r) for r in db.execute(
            "SELECT s.value, k.start, k.end, " + fields + " FROM CUPTI_ACTIVITY_KIND_KERNEL k "
            "LEFT JOIN StringIds s ON k.shortName = s.id ORDER BY k.start, k.end, k.rowid")]
        # Graph nodes that are not kernels. nsys creates the tables only when such work exists.
        for name, table in (("memcpy", "CUPTI_ACTIVITY_KIND_MEMCPY"), ("memset", "CUPTI_ACTIVITY_KIND_MEMSET")):
            have = {r[1] for r in db.execute(f"PRAGMA table_info({table})")}
            if not have:
                continue
            missing = set(columns) - have
            if missing:
                raise ValueError(f"missing {table} columns: " + ", ".join(sorted(missing)))
            rows += [Kernel(name, *r, copy=True) for r in db.execute(
                "SELECT k.start, k.end, " + fields + f" FROM {table} k WHERE k.graphNodeId IS NOT NULL AND k.graphNodeId != 0")]
    rows.sort(key=lambda r: (r.start, r.end))
    return rows


def decode_replays(rows, decode_only=False):
    pf_end = max((r.end for r in rows if r.name in PREFILL and not r.copy), default=None)
    if pf_end is None and not decode_only:
        raise ValueError("no prefill marker; use --decode-only only for a decode-only capture")
    if pf_end is not None and decode_only:
        raise ValueError("prefill present in a --decode-only capture")
    groups = collections.defaultdict(list)
    anchors = collections.Counter()
    unclassified = set()
    for r in rows:
        if pf_end is not None and r.end <= pf_end:
            continue
        split = bool(not r.copy and r.name and r.name.startswith(STEP))
        key = r.scope()[:3] + (r.launch,)
        if not r.launch or r.node is None or r.node <= 0:
            if r.launch:
                unclassified.add(key)
            if split:
                raise ValueError("split kernel lacks graph launch/node IDs; capture graph nodes, not eager mode")
            continue
        groups[key].append(r)
        if split:
            anchors[key] += 1

    replays = []
    scopes = set()
    for key, count in anchors.items():
        g = groups[key]
        if key in unclassified:
            raise ValueError(f"launch {key[-1]} has kernels without graph node IDs")
        if count != 48:
            raise ValueError(f"launch {key[-1]} has {count} split kernels, expected 48")
        if len({r.node for r in g}) != len(g):
            raise ValueError(f"launch {key[-1]} has duplicate graph node IDs; ambiguous replay")
        if any(r.name is None or r.end <= r.start or None in r.scope()
               or (pf_end is not None and r.start < pf_end) for r in g):
            raise ValueError(f"launch {key[-1]} has incomplete or invalid kernel rows")
        scopes.update(r.scope() for r in g)
        replays.append(g)
    if len(scopes) > 1:
        raise ValueError("multiple decode process/device/context/stream scopes; capture one plain request")
    if len(replays) <= WARMUP:
        raise ValueError(f"too few complete decode replays: {len(replays)}; need at least {WARMUP + 1}")
    replays.sort(key=lambda g: g[0].start)
    # Plain decode repeats one captured graph; a truncated trace can still contain
    # all 48 split nodes, so also require its complete node/name signature to agree.
    first = {(r.node, r.name) for r in replays[0]}
    if any({(r.node, r.name) for r in g} != first for g in replays[1:]):
        raise ValueError("decode graph node set changed; trace may contain a partial replay")
    if any(max(r.end for r in a) > b[0].start for a, b in zip(replays, replays[1:])):
        raise ValueError("decode replays overlap; capture a single plain decode stream")
    return replays[WARMUP:]


def summarize(replays):
    steps = len(replays)
    by = collections.defaultdict(lambda: [0, 0])
    hist = collections.Counter()
    overlaps = 0
    dur = collections.defaultdict(list)
    for g in replays:
        for r in g:
            dur[r.name, r.copy].append(r.end - r.start)
        for a, b in zip(g, g[1:]):
            gap_ns = b.start - a.end
            overlaps += gap_ns < 0
            ns = max(0, gap_ns)
            bucket = next((i for i, e in enumerate(BUCKETS) if ns <= e * 1000), len(BUCKETS))
            hist[bucket] += 1
            pair = by[(a.name, b.name)]
            pair[0] += 1
            pair[1] += ns
    pairs = [{"a": a, "b": b, "per_step": n / steps, "us_per_step": ns / (1000 * steps),
              "mean_us": ns / (1000 * n)} for (a, b), (n, ns) in by.items()]
    pairs.sort(key=lambda p: (-p["us_per_step"], p["a"], p["b"]))
    kernels = [{"name": n, "copy": c, "per_step": len(d) / steps, "us_per_step": sum(d) / (1000 * steps),
                "min_us": min(d) / 1000, "median_us": statistics.median(d) / 1000} for (n, c), d in dur.items()]
    kernels.sort(key=lambda k: (-k["us_per_step"], k["name"]))
    total = sum(ns for _, ns in by.values()) / (1000 * steps)
    ends = [max(r.end for r in g) for g in replays]
    cross = [(b[0].start - end) / 1000 for end, b in zip(ends, replays[1:])]
    span = (ends[-1] - replays[0][0].start) / (1000 * steps)
    return {
        "steps": steps,
        "gap_scope": "within_replay",
        "busy_us": sum(r.end - r.start for g in replays for r in g if not r.copy) / (1000 * steps),
        "copy_us": sum(r.end - r.start for g in replays for r in g if r.copy) / (1000 * steps),
        "kernels_per_step": sum(not r.copy for g in replays for r in g) / steps,
        "kernels": kernels,
        "span_us": span,
        "gap_us": total,
        "gap_share_of_span": total / span,
        "overlapped_pairs": overlaps / steps,
        "hist": {("<=%g" % BUCKETS[i]) if i < len(BUCKETS) else ">%g" % BUCKETS[-1]: n / steps
                 for i, n in sorted(hist.items())},
        "boundaries_per_step": sum(hist.values()) / steps,
        "pairs": pairs,
        "inter_replay": {"boundaries": len(cross), "gap_us": sum(cross) / steps,
                         "mean_us": sum(cross) / len(cross) if cross else None},
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("sqlite")
    ap.add_argument("--json")
    ap.add_argument("--top", type=int, default=25)
    ap.add_argument("--decode-only", action="store_true")
    a = ap.parse_args(argv)
    try:
        s = summarize(decode_replays(load(a.sqlite), decode_only=a.decode_only))
    except (ValueError, sqlite3.Error) as e:
        ap.error(str(e))
    print("steps %d  kernels %.1f/step  kernel sum %.1f us/step  copies %.1f us/step  trace span %.1f us/step" %
          (s["steps"], s["kernels_per_step"], s["busy_us"], s["copy_us"], s["span_us"]))
    print("within-replay gaps %.1f us/step (%.1f%% of trace span), boundaries %.1f/step, overlaps %.1f/step" %
          (s["gap_us"], 100 * s["gap_share_of_span"], s["boundaries_per_step"], s["overlapped_pairs"]))
    cross = s["inter_replay"]
    print("cross-replay %.1f us/step (%d boundaries; excluded from fusion ranking)" %
          (cross["gap_us"], cross["boundaries"]))
    print("within-replay histogram per step:", {k: round(v, 1) for k, v in s["hist"].items()})
    print("kernel durations, traced (launch and drain included; min / median us):")
    for k in s["kernels"][:a.top]:
        print("%8.1f us  %5.1f/step  %.2f / %.2f  %s" %
              (k["us_per_step"], k["per_step"], k["min_us"], k["median_us"], k["name"]))
    print("within-replay gaps only (largest first; not a speedup prediction and not an upper bound of fusion):")
    for p in s["pairs"][:a.top]:
        print("%7.1f us  %5.1f/step  mean %.2f  %s -> %s" %
              (p["us_per_step"], p["per_step"], p["mean_us"], p["a"], p["b"]))
    if a.json:
        with open(a.json, "w") as f:
            json.dump(s, f, indent=1, allow_nan=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())

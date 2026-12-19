#!/usr/bin/env python3
"""v3.0.483 G3: where the tool time goes, from the pi sessions. usage: g3_tools.py <out dir> [--think high]   Prints times and command heads only."""
import collections, glob, json, os, re, sys
out = sys.argv[1]; think = sys.argv[sys.argv.index("--think") + 1] if "--think" in sys.argv else "high"; C = []; E = collections.Counter(); N = collections.Counter()
from datetime import datetime
ts = lambda e: datetime.fromisoformat(e["timestamp"].replace("Z", "+00:00")).timestamp()
for f in glob.glob("%s/*/*.%s.r[1-3]/sessions/**/*.jsonl" % (out, think), recursive=True):
    arm, name = os.path.relpath(f, out).split("/")[:2]; call = {}
    for l in open(f):
        e = json.loads(l); m = e.get("message") or {}
        if not isinstance(m.get("content"), list) and m.get("role") != "toolResult": continue
        if m.get("role") == "assistant":
            for c in m["content"]:
                if c.get("type") == "toolCall": call[c["id"]] = (ts(e), c["name"], c.get("arguments") or {})
        elif m.get("role") == "toolResult" and m.get("toolCallId") in call:
            t0, n, a = call.pop(m["toolCallId"]); C.append((ts(e) - t0, arm, name, n, str(a.get("command", a.get("path", ""))).replace("\n", " ; ")[:170], a.get("timeout"))); N[arm] += 1; E[arm] += bool(m.get("isError"))
    for t0, n, a in call.values(): C.append((-1, arm, name, n, "UNFINISHED " + str(a.get("command", "")).replace("\n", " ; ")[:170], a.get("timeout")))
for arm in ("qwen", "glimmer"):
    x = [c for c in C if c[1] == arm]; s = sum(c[0] for c in x if c[0] > 0); L = [c for c in x if c[0] >= 60]
    print("%s: calls %d, errors %d, total %.0f s; calls of 60 s or more: %d = %.0f s" % (arm, N[arm], E[arm], s, len(L), sum(c[0] for c in L)))
    for c in sorted(x, key=lambda c: -c[0])[:14]: print("   %6.0f  %-28s %-5s %s %s" % (c[0], c[2], c[3], c[4], "timeout=%s" % c[5] if c[5] else ""))
    for c in x:
        if c[0] < 0: print("   ", c[2], c[4], c[5])

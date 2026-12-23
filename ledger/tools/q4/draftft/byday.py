#!/usr/bin/env python3
"""Splits prep.py's files of set.py's requests by day: the sessions that began on <day> or later become a held-out set of their own.

usage: byday.py <capture root> <YYYY-MM-DD> <data dir> <out: earlier> <out: later>
"""
import collections, datetime, os, random, sys
import numpy as np

L = os.path.expanduser("~/inkling-lab-v3")
sys.path.insert(0, L + "/scratch/v2")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import capture_gw as cg
import hashlib, json

root, day, src, a, b = sys.argv[1:6]
key = lambda m: hashlib.sha256(json.dumps(m["messages"][:2], sort_keys=True).encode()).hexdigest()
kept_out = {key(json.loads(l)["body"]) for l in open(L + "/runs/q4/v2s0/replay_set.jsonl")}
blobs, ses = cg.load_blobs(root), collections.OrderedDict()
for r in cg.records(root):  # the same sessions in the same order as set.py
    if r.get("status") != 200 or not r.get("headers", {}).get("user-agent", "").startswith("pi") or "request" not in r or r.get("path") != "/v1/chat/completions":
        continue
    m = cg.restore(r, blobs)
    if len(m.get("messages") or []) >= 2 and key(m) not in kept_out:
        ses.setdefault(r.get("session") or key(m), []).append((r["ts"], m["messages"][:2]))
order = list(ses)
random.Random(20261222).shuffle(order)
t0 = datetime.datetime.fromisoformat(day).timestamp()
late = {i for i, s in enumerate(order) if ses[s][0][0] >= t0}
req = np.load(src + "/req.npy")
is_late = np.isin(req[:, 3], list(late))
for d, q in ((a, req[~is_late]), (b, req[is_late])):
    os.makedirs(d, exist_ok=True)
    for f in ("seq", "ctx", "did", "dpr"):
        p = f"{d}/{f}.npy"
        os.path.lexists(p) and os.remove(p)
        os.symlink(os.path.realpath(f"{src}/{f}.npy"), p)
    q = q.copy()
    if d == b:
        q[:, 4] = 1
    np.save(d + "/req.npy", q)
    print(d, "requests", len(q), "generated", int((q[:, 2] - q[:, 1]).sum()), "sessions", len(set(q[:, 3])))

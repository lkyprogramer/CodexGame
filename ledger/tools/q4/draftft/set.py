#!/usr/bin/env python3
"""The requests a draft learns from: pi sessions the capture gateway stored, restored byte for byte. Runs on the 4090 only; bodies stay there.

usage: set.py <capture root> <out.jsonl> [--per-session 40] [--max-tokens 2500] [--hold 40]
Sessions in a fixed random order, the held-out ones first; a session's requests stay in order (one line {"hold", "s", "body", "path"}).
Sessions of the acceptance set (the fork's Pi replay) are left out by their bodies' hashes.
"""
import argparse, collections, hashlib, json, os, random, sys

L = os.path.expanduser("~/inkling-lab-v3")
sys.path.insert(0, L + "/scratch/v2")
import capture_gw as cg

a = argparse.ArgumentParser()
a.add_argument("root"), a.add_argument("out")
a.add_argument("--per-session", type=int, default=40), a.add_argument("--max-tokens", type=int, default=2500), a.add_argument("--hold", type=int, default=40)
a.add_argument("--pick", type=int, help="this many requests at random of each session that is not held out, with reasoning_effort high or xhigh")
a = a.parse_args()
key = lambda b: hashlib.sha256(json.dumps(b["messages"][:2], sort_keys=True).encode()).hexdigest()
kept_out = {key(json.loads(l)["body"]) for l in open(L + "/runs/q4/v2s0/replay_set.jsonl")}
blobs = cg.load_blobs(a.root)
ses, skip = collections.OrderedDict(), collections.Counter()
for r in cg.records(a.root):
    if r.get("status") != 200 or not r.get("headers", {}).get("user-agent", "").startswith("pi") or "request" not in r or r.get("path") != "/v1/chat/completions":
        skip["other"] += 1
        continue
    b = cg.restore(r, blobs)
    if len(b.get("messages") or []) < 2:
        skip["short"] += 1
        continue
    if key(b) in kept_out:
        skip["acceptance set"] += 1
        continue
    ses.setdefault(r.get("session") or key(b), []).append(b)
order = list(ses)
random.Random(20261222).shuffle(order)
n, rnd = 0, random.Random(7)
with open(a.out, "w") as f:
    for i, s in enumerate(order):
        if a.pick and i < a.hold:
            continue
        pick = ses[s][: a.per_session]
        if a.pick:
            pick = [dict(ses[s][k], reasoning_effort=rnd.choice(["high", "xhigh", "xhigh"])) for k in sorted(rnd.sample(range(len(ses[s])), min(a.pick, len(ses[s]))))]
        for b in pick:
            b.pop("max_tokens", None)
            b["max_completion_tokens"] = min(b.get("max_completion_tokens") or a.max_tokens, a.max_tokens)
            f.write(json.dumps({"hold": i < a.hold, "s": i, "path": "/v1/chat/completions", "body": b}) + "\n")
            n += 1
print("sessions", len(order), "requests", n, "left out", dict(skip))

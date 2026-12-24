#!/usr/bin/env python3
"""Requests for the draft's records: pi sessions the capture gateway stored (runs on the 4090 only; bodies stay there).

n24/set2.py with --since: sessions that began before that day (used by an earlier round) are left out.
usage: pick_set.py <capture root> <out.jsonl> <first held-out day, UTC> <first day to take whole> [--since day] [--old n] [--hold n] [--per-session n]
Held out: sessions that began on the first day given or later (--hold of them, the long ones first, then at random). Trained on: all sessions of the days from the second one, and
--old requests of earlier sessions at random. Of a long session --per-session requests, evenly spread, the last one always.
"""
import argparse, collections, datetime, hashlib, json, os, random, sys

L = os.path.expanduser("~/inkling-lab-v3")
sys.path.insert(0, L + "/scratch/v2")
import capture_gw as cg

a = argparse.ArgumentParser()
for k in ("root", "out", "late", "whole"):
    a.add_argument(k)
a.add_argument("--since", default=""), a.add_argument("--old", type=int, default=900), a.add_argument("--hold", type=int, default=250), a.add_argument("--per-session", type=int, default=40), a.add_argument("--max-tokens", type=int, default=2500)
a = a.parse_args()
key = lambda b: hashlib.sha256(json.dumps(b["messages"][:2], sort_keys=True).encode()).hexdigest()
kept_out = {key(json.loads(l)["body"]) for l in open(L + "/runs/q4/v2s0/replay_set.jsonl")}
blobs, ses = cg.load_blobs(a.root), collections.OrderedDict()
for r in cg.records(a.root):
    if r.get("status") != 200 or not r.get("headers", {}).get("user-agent", "").startswith("pi") or "request" not in r or r.get("path") != "/v1/chat/completions":
        continue
    b = cg.restore(r, blobs)
    if len(b.get("messages") or []) >= 2 and key(b) not in kept_out:
        ses.setdefault(r.get("session") or key(b), []).append((r["ts"], b))
day = lambda v: datetime.datetime.fromtimestamp(v[0][0], datetime.timezone.utc).strftime("%Y-%m-%d")
ses = collections.OrderedDict((k, v) for k, v in ses.items() if day(v) >= a.since)
rnd = random.Random(20261224)
names = list(ses)
rnd.shuffle(names)
late, whole, old = [s for s in names if day(ses[s]) >= a.late], [s for s in names if a.whole <= day(ses[s]) < a.late], [s for s in names if day(ses[s]) < a.whole]


def pick(v):
    n, m = len(v), a.per_session
    return v if n <= m else [v[i] for i in sorted({round(k * (n - 1) / (m - 1)) for k in range(m)})]


part, n = [], 0
for s in old:
    if n >= a.old:
        break
    part.append(s)
    n += len(pick(ses[s]))
train = whole + part
big = [s for s in late if max(sum(len(json.dumps(m)) for m in b["messages"]) for _, b in ses[s]) > 120000]
late = big + [s for s in late if s not in big]
rnd.shuffle(train)
out, count = os.open(a.out, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), collections.Counter()
with open(out, "w") as f:
    for i, (s, h) in enumerate([(s, True) for s in late[: a.hold]] + [(s, False) for s in train]):
        for _, b in pick(ses[s]):
            b = dict(b)
            b.pop("max_tokens", None)
            b["max_completion_tokens"] = min(b.get("max_completion_tokens") or a.max_tokens, a.max_tokens)
            f.write(json.dumps({"hold": h, "s": i, "path": "/v1/chat/completions", "body": b}) + "\n")
            c = sum(len(json.dumps(m)) for m in b["messages"])
            count["held out" if h else "whole days" if s in whole else "earlier"] += 1
            count["over 120k chars, " + ("held out" if h else "training")] += c > 120000
print("sessions held out", min(len(late), a.hold), "of", len(late), "whole", len(whole), "earlier", len(part), "of", len(old), "requests", dict(count))

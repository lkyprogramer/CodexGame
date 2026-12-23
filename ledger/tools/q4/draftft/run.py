#!/usr/bin/env python3
"""Sends the requests of set.py one by one until the end, <seconds> have passed or <out>.stop exists; one line per request (its session, held out or not).

usage: run.py <set.jsonl> <host> <port> <out.jsonl> <seconds> [--from i]
"""
import http.client, json, os, sys, time

path, host, port, out, limit = sys.argv[1], sys.argv[2], int(sys.argv[3]), sys.argv[4], float(sys.argv[5])
first = int(sys.argv[7]) if len(sys.argv) > 7 else 0
t0, bad = time.time(), 0
with open(path) as f, open(out, "w") as o:
    for i, l in enumerate(f):
        if i < first:
            continue
        if time.time() - t0 > limit or os.path.exists(out + ".stop"):
            break
        x = json.loads(l)
        b = dict(x["body"], seed=990000 + i, stream=False)
        b.pop("stream_options", None)
        c = http.client.HTTPConnection(host, port, timeout=1800)
        c.request("POST", x["path"], json.dumps(b), {"Content-Type": "application/json", "User-Agent": "draft-set"})
        r = c.getresponse()
        y = r.read()
        u = json.loads(y).get("usage", {}) if r.status == 200 else {}
        bad += r.status != 200
        o.write(json.dumps({"i": i, "s": x["s"], "hold": x["hold"], "status": r.status, "in": u.get("prompt_tokens"), "out": u.get("completion_tokens")}) + "\n")
        o.flush()
print("sent", i - first + 1, "bad", bad, "seconds", int(time.time() - t0))

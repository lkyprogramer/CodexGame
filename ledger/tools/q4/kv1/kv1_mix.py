#!/usr/bin/env python3
"""KV-1: the Pi replay set's conversations interleaved, so that almost every request is another conversation's than the last.

  build <replay_set.jsonl> <out.jsonl>   every conversation (grouped by its messages up to the first user turn) thinned to at most
        12 requests (its last one kept), taken in turn; answers cut at 48 tokens; the longest conversation interactive, the others
        background. Runs on the 4090 only: request bodies stay there.
  table <requests.jsonl>                 per request: prompt, reuse path, what the switch did and its times (no content)
"""
import collections, hashlib, json, statistics, sys


def build(src, out):
    g = collections.OrderedDict()
    for l in open(src):
        x = json.loads(l)
        m = x["body"]["messages"]
        u = next(i for i, t in enumerate(m) if t["role"] == "user")
        g.setdefault(hashlib.sha256(json.dumps(m[:u + 1]).encode()).hexdigest(), []).append(x)
    size = lambda x: len(json.dumps(x["body"]["messages"]))
    main = max(g, key=lambda k: size(g[k][-1]))
    q = {}
    for k, v in g.items():
        step = max(1, -(-len(v) // 12))
        q[k] = v[(len(v) - 1) % step::step]
    n = 0
    with open(out, "w") as f:
        while any(q.values()):
            for k in list(q):
                if q[k]:
                    x = q[k].pop(0)
                    b = dict(x["body"], max_completion_tokens=48)
                    f.write(json.dumps({"i": n, "path": x["path"], "priority": None if k == main else "background", "body": b}) + "\n")
                    n += 1
    print("requests %d of %d conversations" % (n, len(g)))


def rows(path):
    return [x["data"] for x in map(json.loads, open(path)) if x.get("event") == "request_end" and "prompt_tokens" in x["data"]]


def table(path):
    r = rows(path)
    print(" i prompt  reused path     switch         park_ms (demote restore) grow_ms prefill_ms dev(n,MiB) host(n,MiB) moves class")
    for i, d in enumerate(r):
        s = d.get("park_split_ms") or [0, 0]
        print("%3d %6d %6d %-8s %-14s %7.1f (%6.1f %6.1f) %7.1f %9.1f  %d,%5d  %d,%5d  %s %s" % (
            i, d["prompt_tokens"], d["reused_tokens"], d["reuse"], d["park"], d["park_ms"], s[0], s[1], d.get("grow_ms") or 0.0, d["prefill_ms"],
            d["parked"][0], d["parked"][1] >> 20, d["host_parked"][0], d["host_parked"][1] >> 20, d["park_moves"], d["class"][:2]))
    main = [d for d in r if d["class"] == "interactive"]
    print("interactive requests %d, of them back from the host %d" % (len(main), sum(d["park"].endswith("host") and d["park"] != "parked-host" for d in main)))
    by = collections.defaultdict(list)
    for d in r:
        by[d["park"] or "-"].append(d["park_ms"] + (d.get("grow_ms") or 0.0))
    for k, v in sorted(by.items()):
        print("%-14s n %3d  p50 %8.1f ms  max %8.1f ms  sum %9.1f ms" % (k, len(v), statistics.median(v), max(v), sum(v)))


if __name__ == "__main__":
    {"build": build, "table": table}[sys.argv[1]](*sys.argv[2:])

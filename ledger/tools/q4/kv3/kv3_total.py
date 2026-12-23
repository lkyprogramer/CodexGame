#!/usr/bin/env python3
"""KV-3: what merged decode rounds gain in all. usage: kv3_total.py <solo requests.jsonl> <requests.jsonl> ...

Every request of the first log ran alone. The others ran several at once: a round's time is split evenly over the requests in it, so
that the sum over the requests is the time the device spent decoding; the gain is the time the same tokens took alone over that."""
import json, sys


def ends(path):
    for l in open(path):
        r = json.loads(l)
        r = r.get("data", r)
        if r.get("phase") == "worker" and r.get("rounds"):
            yield r


solo = {}
for r in ends(sys.argv[1]):
    k = json.dumps(r["prompt"])
    solo[k] = (r["own_ms"][1] if r.get("own_ms") else r["decode_ms"]) / r["worker_enqueued_tokens"]
for p in sys.argv[2:]:
    alone = wall = own = 0.0
    n = miss = rounds = tokens = 0
    m = [0] * 4
    for r in ends(p):
        k = json.dumps(r["prompt"])
        if k not in solo:
            miss += 1
            continue
        x = r.get("merged") or [0, 0, 0, 0]
        c = x[1] / x[0] if x[0] else 1.0
        f = x[0] / r["rounds"]
        n += 1
        rounds += r["rounds"]
        tokens += r["worker_enqueued_tokens"]
        m = [a + b for a, b in zip(m, x)]
        own += r["own_ms"][1]
        wall += r["own_ms"][1] * ((1 - f) + f / c)
        alone += solo[k] * r["worker_enqueued_tokens"]
    print(p.split("/")[-1], f"requests {n} (without a solo run {miss}), tokens {tokens}, rounds {rounds}, merged {m[0]} with {m[1] / max(1, m[0]):.2f} requests and {m[2] / max(1, m[0]):.2f} rows, tokens/round {tokens / max(1, rounds):.2f}; device {wall:.0f} ms for {alone:.0f} ms alone: {alone / wall:.3f}x; own speed {alone / own:.3f}")

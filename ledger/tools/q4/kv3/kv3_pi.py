#!/usr/bin/env python3
"""Two arms of the same requests in the same order (request logs with rounds): prefill and decode time, and the time of a round.

usage: kv3_pi.py <new requests.jsonl> <old requests.jsonl>
Requests are paired in order and used when both ran the same rounds (drafts and kept counts); a round is propose + verify, emit and commit.
"""
import json, random, statistics as st, sys

a, b = ([d for d in (json.loads(l)["data"] for l in open(p)) if "decode_ms" in d] for p in sys.argv[1:3])
pairs, skip = [], 0
for x, y in zip(a, b):
    rx, ry = x.get("round_log") or [], y.get("round_log") or []
    if [r[:4] for r in rx] == [r[:4] for r in ry] and rx:
        pairs.append((x, y))
    else:
        skip += 1
print(f"requests {len(a)} / {len(b)}, paired {len(pairs)}, not the same rounds {skip}")
def per(f):
    v = [(f(x), f(y)) for x, y in pairs]
    r = sum(p for p, _ in v) / sum(q for _, q in v)
    rnd, bs = random.Random(1), []
    for _ in range(2000):
        s = [v[rnd.randrange(len(v))] for _ in v]
        bs.append(sum(p for p, _ in s) / sum(q for _, q in s))
    bs.sort()
    return f"{r:.4f} (95% {bs[50]:.4f} to {bs[1949]:.4f})"
print("prefill_ms", per(lambda x: x["prefill_ms"]), " decode_ms", per(lambda x: x["decode_ms"]))
print("round", per(lambda x: sum(r[4] + r[5] for r in x["round_log"])), " propose", per(lambda x: sum(r[4] for r in x["round_log"])), " verify+commit", per(lambda x: sum(r[5] for r in x["round_log"])))
rows = {}
for x, y in pairs:
    for r, q in zip(x["round_log"], y["round_log"]):
        full = r[2] == len(r[1])
        rows.setdefault((len(r[1]) + 1, full), []).append((r[5], q[5]))
for k in sorted(rows):
    v = rows[k]
    print(f"rows {k[0]} {'all kept' if k[1] else 'part    '} n {len(v):6d}  verify+commit us {st.median(p for p, _ in v):8.0f} / {st.median(q for _, q in v):8.0f}  mean {st.mean(p for p, _ in v):8.0f} / {st.mean(q for _, q in v):8.0f}")
n = sum(len(x["round_log"]) for x, _ in pairs)
t = [sum(r[4] + r[5] for r in x["round_log"]) for x, _ in pairs], [sum(r[4] + r[5] for r in y["round_log"]) for _, y in pairs]
print(f"rounds {n}, us a round {sum(t[0]) / n:.0f} / {sum(t[1]) / n:.0f}")

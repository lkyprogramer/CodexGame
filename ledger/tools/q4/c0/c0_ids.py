#!/usr/bin/env python3
"""C0 inputs, written on the 4090 only (they hold request content): six token streams of the replayed pi requests and one document,
and the mixed verify rows (row i from stream i mod 4), for c0_measure.sh. usage: c0_ids.py <replay requests.jsonl> <doc.ids> <out dir>"""
import json, sys, os
rows = [json.loads(l) for l in open(sys.argv[1])]
e = [r["data"] for r in rows if r["event"] == "request_end" and len(r["data"]["tokens"]) >= 64]
doc = [int(x) for x in open(sys.argv[2]).read().split()]
O = sys.argv[3]; os.makedirs(O, exist_ok=True)
def near(n, used):
    return min((x for x in e if id(x) not in used), key=lambda x: abs(len(x["prompt"]) - n))
used, S = set(), {}
for name, n in (("s12k", 12000), ("s60k", 60000), ("s150k", 150000), ("s5k", 4900), ("s3k", 2500)):
    x = near(n, used); used.add(id(x)); S[name] = (x["prompt"], x["tokens"])
S["doc8k"] = (doc[:8192], doc[8192:8192 + 256])
for k, (p, _) in S.items(): open(f"{O}/{k}.ids", "w").write(" ".join(map(str, p)))
mix = [S[k][1] for k in ("s12k", "s60k", "s5k", "doc8k")]
for j, off in enumerate((4, 40)):
    open(f"{O}/mix{j + 1}.ids", "w").write(" ".join(str(mix[i % 4][off + i // 4]) for i in range(16)))
print({k: (len(p), len(t)) for k, (p, t) in S.items()})

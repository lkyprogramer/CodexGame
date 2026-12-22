#!/usr/bin/env python3
"""C0 forced-route cases: rows of 1 to 6 sessions side by side with the routed experts those sessions used (route_*.json of
c0_measure.sh), for qwen4-prof --force. usage: c0_cases.py <run dir> <out.json>; prints the distinct experts per visit of each shape"""
import json, sys, random
D, out = sys.argv[1:3]
S = ["s12k", "s60k", "s150k", "s5k", "s3k", "doc8k"]
R = {s: next(p for p in json.load(open(f"{D}/route_{s}.json"))["phases"] if p["name"] == "decode")["route_ids"] for s in S}
V = len(R[S[0]][0]); K = len(R[S[0]][0][0]); rnd = random.Random(7); cases, dist = [], {}
def case(sess, k):
    rows = [R[s][o + i] for s in sess for o in [rnd.randrange(0, 96 - k)] for i in range(k)]
    return [[e for r in rows for e in r[v]] for v in range(V)]
shapes = [(1, k) for k in (1, 2, 3, 4, 5, 6, 8)] + [(2, k) for k in (1, 2, 3, 4)] + [(3, 1), (3, 2), (4, 1), (4, 2), (5, 1), (6, 1)]
for b, k in shapes:
    for j in range(6):
        ids = case(rnd.sample(S, b), k); cases.append({"name": f"b{b}k{k}#{j}", "rows": b * k, "ids": ids})
    big = [sum(len(set(v)) for v in case(rnd.sample(S, b), k)) / V for _ in range(400)]
    dist[f"b{b}k{k}"] = round(sum(big) / len(big), 1)
json.dump(cases, open(out, "w")); print(json.dumps({"visits": V, "top_k": K, "distinct_per_visit": dist}))

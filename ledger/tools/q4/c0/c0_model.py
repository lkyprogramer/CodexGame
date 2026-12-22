#!/usr/bin/env python3
"""C0 model: tokens per second when 1 to 4 sessions share verify launches of at most 8 rows. Measured: verify ms by sessions and rows
(force.json), the drafts offered and accepted in each production round (round_log of the 102 replayed pi requests), the draft's and the
round's other time. Assumed (ranges printed): the draft for several sessions in one launch or one after another, and each further
session's own work (its GDN / index state, commit, sampling). usage: c0_model.py <force.json> <requests.jsonl>; prints aggregates only"""
import json, sys, random, collections
P = json.load(open(sys.argv[1]))["phases"]; g = collections.defaultdict(list)
for p in P:
    if "#" in str(p["name"]): b, k = p["name"].split("#")[0][1:].split("k"); g[int(b), int(b) * int(k)].append(p["steady_wall_ms"] / p["steady_reps"])
T = {k: sum(v) / len(v) for k, v in g.items()}
T[3, 8] = (T[2, 8] + T[4, 8]) / 2
def verify(b, rows):
    xs = sorted(r for bb, r in T if bb == b)
    if rows > xs[-1]: return T[b, xs[-1]] + (T[b, xs[-1]] - T[b, xs[-2]]) / (xs[-1] - xs[-2]) * (rows - xs[-1])  # only used for the 16-row what-if
    lo = max([x for x in xs if x <= rows], default=xs[0]); hi = min([x for x in xs if x >= rows], default=xs[-1])
    return T[b, lo] if lo == hi else T[b, lo] + (T[b, hi] - T[b, lo]) * (rows - lo) / (hi - lo)
E = [json.loads(l) for l in open(sys.argv[2])]; E = [r["data"] for r in E if r["event"] == "request_end" and r["data"].get("round_log")]
Q = [[(len(x[1]), x[2]) for x in e["round_log"]] for e in E]; n = sum(map(len, Q)); lg = [x for e in E for x in e["round_log"]]
dr = sum(x[4] for x in lg) / n / 1e3; ve = sum(x[5] for x in lg) / n / 1e3; dec = sum(e["decode_ms"] for e in E) / n
tok = sum(a + 1 for q in Q for _, a in q) / n
print(f"rounds {n}, tokens/round {tok:.3f}, rows/round {sum(d + 1 for q in Q for d, _ in q) / n:.2f}, ms: draft {dr:.2f} verify {ve:.2f} whole {dec:.2f}, solo {1e3 * tok / dec:.0f} tok/s")
print("tokens/round when at most c drafts are verified", {c: round(sum(min(a, c) + 1 for q in Q for _, a in q) / n, 2) for c in range(8)})
base = sum(verify(1, d + 1) for q in Q for d, _ in q) / n; other = dec - dr - base
print(f"solo model: verify {base:.2f}, other {other:.2f}")
W = [len(q) for q in Q]; rnd = random.Random(1)
def shares(offer, prio, cap):
    left = cap - len(offer); give = [0] * len(offer)
    if prio: give[0] = min(offer[0], left); left -= give[0]
    while left and any(x < o for x, o in zip(give, offer)):
        for i, o in enumerate(offer):
            if left and give[i] < o: give[i] += 1; left -= 1
    return give
def run(b, prio, lane, batched, rounds=40000, cap=8):
    ms = 0; t = [0] * b
    for _ in range(rounds):
        x = [rnd.choice(q) for q in rnd.choices(Q, W, k=b)]
        s = shares([d for d, _ in x], prio, cap)
        ms += verify(b, b + sum(s)) + other + (b - 1) * lane + (dr + 0.2 * (b - 1) if batched else dr * b)
        for i, ((_, a), c) in enumerate(zip(x, s)): t[i] += min(a, c) + 1
    return 1e3 * sum(t) / ms, [1e3 * v / ms for v in t], ms / rounds
solo = 1e3 * tok / dec
for b in (2, 3, 4):
    for prio in (0, 1):
        for name, lane, bat in (("good", 0.3, 1), ("middle", 0.7, 1), ("bad", 1.0, 0)):
            a, per, m = run(b, prio, lane, bat)
            print(f"{b} sessions, {'main first' if prio else 'equal'}, {name}: {a:.0f} tok/s = {a / solo:.2f}x, first {per[0]:.0f}, others {sum(per[1:]) / (b - 1):.0f}, round {m:.1f} ms")
print("what if the kernels for up to 8 rows took 16 at the same cost per row (not measured: today 9 rows cost 22.9 ms)")
for b in (2, 3, 4):
    for prio in (0, 1):
        a, per, m = run(b, prio, 0.7, 1, cap=16)
        print(f"{b} sessions, {'main first' if prio else 'equal'}, middle, 16 rows: {a:.0f} tok/s = {a / solo:.2f}x, first {per[0]:.0f}, others {sum(per[1:]) / (b - 1):.0f}, round {m:.1f} ms")

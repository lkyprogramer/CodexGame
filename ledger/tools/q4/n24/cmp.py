#!/usr/bin/env python3
"""Arms of one gate (scratch/n24/gate.sh) against its first: speed, drafts kept, the judge's expectation, prefix pool and first tokens.

usage: cmp.py <run dir> <set> <arm> <arm> ...
Requests are paired in order; the texts differ (they are drawn), so times are per token, with a bootstrap over the requests.
"""
import json, random, statistics as st, sys

d, s, arms = sys.argv[1], sys.argv[2], sys.argv[3:]
v = {a: [x["data"] for x in map(json.loads, open(f"{d}/{a}_{s}_requests.jsonl")) if x.get("event") == "request_end" and "decode_ms" in x["data"]] for a in arms}


def ratio(x, y, f, g):
    p = [(f(i), g(i), f(j), g(j)) for i, j in zip(x, y)]
    q = lambda r: (sum(k[0] for k in r) / max(1e-9, sum(k[1] for k in r))) / (sum(k[2] for k in r) / max(1e-9, sum(k[3] for k in r)))
    rnd = random.Random(1)
    b = sorted(q([p[rnd.randrange(len(p))] for _ in p]) for _ in range(1000))
    return f"{q(p):.4f} ({b[25]:.4f} to {b[974]:.4f})"


for a in arms:
    x = v[a]
    n, r = sum(i["worker_enqueued_tokens"] for i in x), sum(i.get("rounds") or 0 for i in x)
    dec, pre = sum(i["decode_ms"] for i in x), sum(i["prefill_ms"] for i in x)
    print(f"{a}: requests {len(x)} tokens {n} rounds {r} kept a round {sum(i.get('accepted') or 0 for i in x) / max(1, r):.4f} decode {dec / 1e3:.1f} s, {dec / max(1, n):.4f} ms a token, {dec / max(1, r):.4f} ms a round; prefill {pre / 1e3:.1f} s of {sum(i['prompt_tokens'] - (i.get('reused_tokens') or 0) for i in x)} new tokens")
    e = [i["judge_expect"] for i in x if i.get("judge_expect")]
    if e:
        one, blk = sum(i[0] for i in e), sum(i[1] for i in e)
        print(f"   expected drafts kept, drawn rounds: one by one {one:.1f}, as a block {blk:.1f} ({blk / max(1e-9, one) - 1:+.2%}); tokens of all rounds {(r + one) / r:.4f} -> {(r + blk) / r:.4f} ({(blk - one) / (r + one):+.2%}, without lookups in both)")
    cold = [i for i in x if (i.get("reuse") or "") in ("", "cold", "none", "pool") or not i.get("reused_tokens")]
    hits = [i for i in x if i.get("pool") and i["pool"] != "stored"]
    kinds = {}
    for i in x:
        kinds.setdefault((i.get("reuse") or "-", i.get("pool") or "-"), []).append(i)
    for k, w in sorted(kinds.items(), key=lambda t: -len(t[1])):
        print(f"   reuse {k[0]:8s} pool {k[1]:8s} n {len(w):4d}  first ms p50 {st.median(i['first_ms'] for i in w):8.1f} mean {st.mean(i['first_ms'] for i in w):8.1f}  prompt p50 {st.median(i['prompt_tokens'] for i in w):.0f}  reused p50 {st.median(i.get('reused_tokens') or 0 for i in w):.0f}")
b = arms[0]
for a in arms[1:]:
    print(f"{a} / {b}: ms a token {ratio(v[a], v[b], lambda i: i['decode_ms'], lambda i: i['worker_enqueued_tokens'])}  ms a round {ratio(v[a], v[b], lambda i: i['decode_ms'], lambda i: i.get('rounds') or 0)}  prefill+begin {ratio(v[a], v[b], lambda i: i['first_ms'], lambda i: 1)}")

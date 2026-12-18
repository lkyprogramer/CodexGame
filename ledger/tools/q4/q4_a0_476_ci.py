#!/usr/bin/env python3
"""v3.0.476 A0, after the verdict: q4_a0_476_verdict.py counted only mode "spec"; the think requests run as "spec-sampled". Per class
(dec 24, greedy 420, think 105, in request order) the H/P ratios of tokens per round, decode ms per output token and ms per round,
with 95% paired bootstrap intervals over requests (4,000 resamples, seed 476). Counts and timings only.
Usage: python3 -I q4_a0_476_ci.py <run dir>"""
import collections, json, os, random, sys
q = sys.argv[1]
def ends(p): return [json.loads(l)["data"] for l in open(p) if l.strip() and json.loads(l).get("event") == "request_end"]
P, H = ends(os.path.join(q, "reqlog_P.jsonl")), ends(os.path.join(q, "reqlog_H.jsonl"))
assert len(P) == len(H) == 549 and all(a.get("prompt_tokens") == b.get("prompt_tokens") for a, b in zip(P, H))
random.seed(476)
for name, lo, hi in (("dec", 0, 24), ("greedy", 24, 444), ("think", 444, 549)):
    it = [(len(a.get("tokens") or []), a.get("rounds") or 0, a.get("decode_ms") or 0, len(b.get("tokens") or []), b.get("rounds") or 0, b.get("decode_ms") or 0)
          for a, b in zip(P[lo:hi], H[lo:hi])]
    modes = dict(collections.Counter(x.get("mode") for x in P[lo:hi] + H[lo:hi]))
    def r(s):
        tp, rp, mp, th, rh, mh = (sum(x[k] for x in s) for k in range(6))
        return (th / rh) / (tp / rp), (mh / th) / (mp / tp), (mh / rh) / (mp / rp)
    tp, rp, mp, th, rh, mh = (sum(x[k] for x in it) for k in range(6))
    pt = r(it); bs = [r([random.choice(it) for _ in it]) for _ in range(4000)]
    ci = lambda k: (sorted(b[k] for b in bs)[100], sorted(b[k] for b in bs)[3899])
    print("%s %d requests %s: P %d tokens %d rounds (%.3f tok/round, %.4f ms/token, %.3f ms/round); H %d tokens %d rounds (%.3f, %.4f, %.3f)"
          % (name, len(it), modes, tp, rp, tp / rp, mp / tp, mp / rp, th, rh, th / rh, mh / th, mh / rh))
    print("  H/P tok/round %.4f [%.4f, %.4f]  ms/token %.4f [%.4f, %.4f]  ms/round %.4f [%.4f, %.4f]" % (pt[0], *ci(0), pt[1], *ci(1), pt[2], *ci(2)))

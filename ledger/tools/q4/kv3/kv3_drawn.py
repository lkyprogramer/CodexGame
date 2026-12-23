#!/usr/bin/env python3
"""Arms that answer the same requests with other draws (request logs with rounds): decode ms per token, tokens per round and the share of
drafts accepted at each depth, with a bootstrap over the requests.

usage: kv3_drawn.py <control requests.jsonl ...> -- <requests.jsonl ...>
"""
import json, random, sys


def load(paths):
    out = []
    for p in paths:
        for l in open(p):
            d = json.loads(l)["data"]
            rl = d.get("round_log")
            if "decode_ms" not in d or not rl:
                continue
            dr = [r for r in rl if not r[6]]
            out.append((sum(r[3] + 1 for r in rl), sum(r[4] + r[5] for r in rl) / 1e3, len(rl), sum(r[3] + 1 for r in dr), sum(r[4] + r[5] for r in dr) / 1e3, len(dr), dr))
    return out


def ratio(v, a, b):
    return sum(x[a] for x in v) / max(1e-9, sum(x[b] for x in v))


cut = sys.argv.index("--")
A, B = load(sys.argv[1:cut]), load(sys.argv[cut + 1 :])
for name, v in (("control", A), ("other", B)):
    n, ok = [0] * 8, [0] * 8
    for x in v:
        for r in x[6]:
            for i in range(len(r[1])):
                n[i] += 1
                ok[i] += r[2] > i
                if r[2] <= i:
                    break
    print(name, "requests", len(v), "tokens", sum(x[0] for x in v), "ms/token %.4f" % ratio(v, 1, 0), "| draft rounds", sum(x[5] for x in v), "tokens/round %.4f" % ratio(v, 3, 5), "ms/round %.4f" % ratio(v, 4, 5), "ms/token %.4f" % ratio(v, 4, 3), "drafts/round %.3f" % (sum(len(r[1]) for x in v for r in x[6]) / max(1, sum(x[5] for x in v))))
    print("  accepted by depth", " ".join("%.4f" % (ok[i] / n[i]) for i in range(7) if n[i]), " reached", n[:7])
rnd = random.Random(1)
for label, a, b in (("all rounds ms/token", 1, 0), ("draft rounds tokens/round", 3, 5), ("draft rounds ms/token", 4, 3)):
    bs = sorted(ratio([B[rnd.randrange(len(B))] for _ in B], a, b) / ratio([A[rnd.randrange(len(A))] for _ in A], a, b) for _ in range(1000))
    print(f"{label}: {ratio(B, a, b) / ratio(A, a, b):.4f} (95% {bs[25]:.4f} to {bs[974]:.4f})")

#!/usr/bin/env python3
"""XB-01 quality: bits per byte of Inkling and Qwen4 on the same XM E1 windows (v3.0.236).

Usage: xb01_bpb.py <inkling e1 jsonl> <qwen4 e1 jsonl> [--reps 2000] [--seed 17]   prints json

Both files are xm-score results (receipt.quality: nll_nats, scored_bytes) of the XM corpus v1 plan. Only items in both
with the same window_sha256 are used (Qwen4's E1 has 283 of Inkling's 299; the 124K long windows are missing). The
scored span starts at the first token boundary at or after the window's scoring point, so the two engines' scored bytes
can differ by a few bytes per item (0.17% at most on the v3.0.236 preview); the output gives the largest relative
difference, and bpb divides each engine's NLL by its own bytes. Groups
as xm.py: e1s/<corpus>, e1l/<corpus>/<len>. Per group: bpb of each engine (sum nll / ln 2 / sum bytes), the
difference qwen4 - inkling and a paired bootstrap 95% interval over items. Bpb is comparable across tokenizers because
both engines score exactly the same bytes; a lower bpb means the model predicts the text better.
"""
import json
import math
import random
import sys


def load(p):
    with open(p) as f:
        return {r["item"]: r for r in (json.loads(l) for l in f if l.strip())}


def group(item):
    parts = item.split("/")
    return "/".join(parts[:2]) if parts[0] == "e1s" else "%s/%s/%s" % (parts[0], parts[1], parts[3])


def bpb(rows):
    return sum(r["receipt"]["quality"]["nll_nats"] for r in rows) / math.log(2) / sum(r["receipt"]["quality"]["scored_bytes"] for r in rows)


def compare(a, b, reps=2000, seed=17):
    common = sorted(i for i in set(a) & set(b) if a[i].get("window_sha256") == b[i].get("window_sha256"))
    mismatch = sorted(i for i in set(a) & set(b) if a[i].get("window_sha256") != b[i].get("window_sha256"))
    sb = lambda r: r["receipt"]["quality"]["scored_bytes"]
    rel = [abs(sb(a[i]) - sb(b[i])) / sb(a[i]) for i in common]
    groups = {}
    for i in common:
        groups.setdefault(group(i), []).append(i)
    rng = random.Random(seed)
    out = {}
    for g, ids in sorted(groups.items()):
        ra, rb = bpb([a[i] for i in ids]), bpb([b[i] for i in ids])
        d = []
        for _ in range(reps):
            s = [ids[rng.randrange(len(ids))] for _ in ids]
            d.append(bpb([b[i] for i in s]) - bpb([a[i] for i in s]))
        d.sort()
        out[g] = {"items": len(ids), "inkling": ra, "qwen4": rb, "qwen4_minus_inkling": rb - ra,
                  "ci95": [d[int(0.025 * reps)], d[int(0.975 * reps) - 1]], "ratio": rb / ra}
    return {"common_items": len(common), "window_mismatch": mismatch, "scored_bytes_differ": sum(x > 0 for x in rel),
            "scored_bytes_max_rel_diff": max(rel, default=0.0),
            "only_inkling": sorted(set(a) - set(b)), "only_qwen4": sorted(set(b) - set(a)), "groups": out}


def main(argv):
    if len(argv) < 2:
        raise SystemExit(__doc__)
    reps = int(argv[argv.index("--reps") + 1]) if "--reps" in argv else 2000
    seed = int(argv[argv.index("--seed") + 1]) if "--seed" in argv else 17
    print(json.dumps(compare(load(argv[0]), load(argv[1]), reps, seed), indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

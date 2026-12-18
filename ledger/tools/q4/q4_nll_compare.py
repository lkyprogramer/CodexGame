#!/usr/bin/env python3
"""Compare two xm-score outputs item by item (exploration and Q4-17 quality checks; v3.0.236).

Usage: q4_nll_compare.py <ref.jsonl> <test.jsonl> [--boot N] [--seed S]

Both files hold one json per line with "item" and "token_nll" (as xm-score writes them). Items present in both are
compared; the window (window_sha256, first_scored_byte) must match. Reports per group (Q4-14d's grouping: e1s/<lang>,
e1l/<lang>/<len>; q4_longdoc.py's lb/<doc>/<L> items are each their own group) the ratio of test's to ref's summed NLL, the pooled ratio with a bootstrap 95% interval over items,
the mean absolute token delta and the share of tokens whose NLL moved by more than 0.05.
"""
import json
import math
import random
import sys


def group_of(item):
    parts = item.split("/")
    if parts[0] == "lb":  # q4_longdoc.py's bins: one group per prefix length
        return item
    return "/".join(parts[:2]) if parts[0] == "e1s" else "/".join(parts[:2] + parts[3:4])


def load(path):
    with open(path) as f:
        return {r["item"]: r for r in (json.loads(l) for l in f if l.strip())}


def compare(ref, test, boot=2000, seed=17):
    errs = []
    items = sorted(set(ref) & set(test))
    if not items:
        return ["no common items"], None
    for it in items:
        a, b = ref[it], test[it]
        for r, name in ((a, "ref"), (b, "test")):
            nl = r.get("token_nll")
            if not isinstance(nl, list) or not nl or not all(isinstance(v, (int, float)) and math.isfinite(v) for v in nl):
                errs.append("%s %s: token NLLs missing or not finite" % (name, it))
        if a.get("window_sha256") != b.get("window_sha256") or a.get("first_scored_byte") != b.get("first_scored_byte"):
            errs.append("%s: windows differ" % it)
        elif len(a.get("token_nll") or []) != len(b.get("token_nll") or []):
            errs.append("%s: %d vs %d token NLLs" % (it, len(a["token_nll"]), len(b["token_nll"])))
    if errs:
        return errs, None
    s0 = {it: math.fsum(ref[it]["token_nll"]) for it in items}
    s1 = {it: math.fsum(test[it]["token_nll"]) for it in items}
    groups = {}
    for it in items:
        g = groups.setdefault(group_of(it), [0.0, 0.0, 0])
        g[0] += s0[it]
        g[1] += s1[it]
        g[2] += 1
    tab = {g: {"items": v[2], "nll_ref": v[0], "nll_test": v[1], "ratio": v[1] / v[0]} for g, v in sorted(groups.items())}
    rng = random.Random(seed)
    boots = []
    for _ in range(boot):
        pick = [items[rng.randrange(len(items))] for _ in items]
        boots.append(math.fsum(s1[i] for i in pick) / math.fsum(s0[i] for i in pick))
    boots.sort()
    toks = [(x, y) for it in items for x, y in zip(ref[it]["token_nll"], test[it]["token_nll"])]
    return [], {
        "items": len(items),
        "tokens": len(toks),
        "groups": tab,
        "pooled_ratio": math.fsum(s1.values()) / math.fsum(s0.values()),
        "pooled_ci95": [boots[int(0.025 * boot)], boots[int(math.ceil(0.975 * boot)) - 1]],
        "mean_abs_token_delta": math.fsum(abs(y - x) for x, y in toks) / len(toks),
        "share_tokens_delta_over_0_05": sum(1 for x, y in toks if abs(y - x) > 0.05) / len(toks),
        "identical_items": sum(1 for it in items if ref[it]["token_nll"] == test[it]["token_nll"]),
    }


def main(argv):
    if len(argv) < 2:
        raise SystemExit(__doc__)
    boot, seed, rest = 2000, 17, argv[2:]
    while rest:
        if rest[0] == "--boot":
            boot = int(rest[1])
        elif rest[0] == "--seed":
            seed = int(rest[1])
        else:
            raise SystemExit("unknown argument " + rest[0])
        rest = rest[2:]
    errs, info = compare(load(argv[0]), load(argv[1]), boot, seed)
    print(json.dumps({"errors": errs, "result": info}, indent=1))
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

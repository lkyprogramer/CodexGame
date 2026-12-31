#!/usr/bin/env python3
"""rules_mq.txt, part 1: near_mx_sum.py <dir with dev/ and held/>. M - A of pair_right by world, two-level bootstrap (worlds, then replicates)."""
import json, os, random, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../runs/q4/r29"))
import nearnames as N
q, W = sys.argv[1], {}
for s in ("dev", "held"):
    items = N.E.read_jsonl("%s/%s/items.jsonl" % (q, s)); wid = {i["id"]: (s, i["meta"]["world"], i["depth"], i["meta"]["variant"]) for i in items}
    for a, reps in (("A", 5), ("M", 5), ("At", 3), ("Mt", 3)):
        for r in range(1, reps + 1):
            runs = N.E.read_jsonl("%s/%s/ev_%s.%d.jsonl" % (q, s, a, r)); d = N.score(items, runs)["depth 2-6"]; ok = {}
            print(s, a, r, "tokens", sum(x["completion_tokens"] or 0 for x in runs), json.dumps({k: d[k] for k in ("worlds", "passed", "error", "pair_right", "world_all_right", "same_name_in_pair", "row_misread")}))
            for x in runs:
                S, w, dep, v = wid[x["id"]]; ok.setdefault((S, w, dep), {})[v] = x["grade"] == "pass"
            for k, o in ok.items(): W.setdefault(a, {}).setdefault(k, []).append(o)
def diff(a, b, f, sets, deep=False):
    ks = [k for k in W[a] if k[0] in sets and (k[2] == 8) == deep]; rnd = random.Random(29)
    def one(keys, boot):
        x = y = 0
        for k in keys:
            A, B = W[a][k], W[b][k]
            if boot: A, B = [rnd.choice(A) for _ in A], [rnd.choice(B) for _ in B]
            x += sum(map(f, A)) / len(A); y += sum(map(f, B)) / len(B)
        return 100 * x / len(keys), 100 * y / len(keys)
    x, y = one(ks, False); s = sorted((lambda t: t[1] - t[0])(one([rnd.choice(ks) for _ in ks], True)) for _ in range(4000))
    return x, y, y - x, s[100], s[3899]
pair, four = (lambda o: o["orig"] and o["swap"]), (lambda o: all(o.values()))
for a, b, n in (("A", "M", "no thinking"), ("At", "Mt", "thinking")):
    for sets in (("dev", "held"), ("held",), ("dev",)):
        for l, f in (("pair_right", pair), ("all four", four)): print("%-11s %-9s %-10s A %.1f%% M %.1f%% M-A %+.1f points [%+.1f, %+.1f]" % ((n, "+".join(sets), l) + diff(a, b, f, sets)))
x = diff("A", "M", pair, ("dev", "held")); print("VERDICT", "CONFIRMED" if x[2] >= 5 and x[3] > 0 else "WORSE" if x[2] <= -5 and x[4] < 0 else "NOT SHOWN")

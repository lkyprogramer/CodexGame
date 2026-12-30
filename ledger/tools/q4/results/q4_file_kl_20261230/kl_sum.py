"""Judges QX2-K. usage: kl_sum.py DIR  (reads g.jsonl g2.jsonl u.jsonl x.jsonl)"""
import json, random, sys
D = sys.argv[1]; R = {k: {x["item"]: x for x in map(json.loads, open(f"{D}/{k}.jsonl"))} for k in ("g", "g2", "u", "x")}
items = sorted(R["g"]); assert all(sorted(v) == items for v in R.values()), "different sequences"
def stat(k, its):
    kl = sorted(v for i in its for v in R[k][i]["kl"]); n = len(kl)
    return dict(kl=sum(kl) / n, p90=kl[int(.9 * n)], p99=kl[int(.99 * n)], top1=sum(sum(R[k][i]["top1"]) for i in its) / n, nll=sum(sum(R[k][i]["nll"]) for i in its) / n)
print("sequences", len(items), "positions", sum(len(R["g"][i]["kl"]) for i in items))
for k in R: print(k, {a: round(b, 5) for a, b in stat(k, items).items()})
rng = random.Random(1)
def ratio(a, b, its):
    m = {i: (sum(R[a][i]["kl"]), sum(R[b][i]["kl"])) for i in its}; f = lambda s: sum(m[i][0] for i in s) / sum(m[i][1] for i in s)
    bs = sorted(f(rng.choices(its, k=len(its))) for _ in range(10000)); return f(its), bs[250], bs[9750]
self_ = ratio("g2", "g", items); print("g2/g %.4f [%.4f, %.4f]" % self_, "rule 1", 0.99 <= self_[0] <= 1.01)
for k in ("u", "x"):
    for name, its in (("all", items), ("A", [i for i in items if i[0] == "A"]), ("N", [i for i in items if i[0] == "N"])):
        r = ratio(k, "g", its); print(f"{k}/g {name} %.3f [%.3f, %.3f]" % r, *(["rule 2", r[0] <= .80 and r[2] < .90] if name == "all" else []))

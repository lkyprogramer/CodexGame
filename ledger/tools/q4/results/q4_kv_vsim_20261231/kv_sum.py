"""rules_qxv.txt. usage: kv_sum.py DIR (fp8, fp8b, v4, v3, v3h, each .S.jsonl and .L.jsonl)"""
import json, random, sys
D = sys.argv[1]; ARMS = ("fp8", "fp8b", "v4", "v3", "v3h"); ok = {a: True for a in ARMS}; rng = random.Random(1)
for s in ("S", "L"):
    R = {a: {x["item"]: x for x in map(json.loads, open(f"{D}/{a}.{s}.jsonl"))} for a in ARMS}; its = sorted(R["fp8"])
    assert all(sorted(v) == its for v in R.values()), "different sequences"
    N = sum(len(R["fp8"][i]["kl"]) for i in its); print("set", s, "sequences", len(its), "positions", N, "tokens", sum(R["fp8"][i]["len"] for i in its), "| fp8 twice the same:", all(R["fp8"][i]["kl"] == R["fp8b"][i]["kl"] for i in its))
    draws = [rng.choices(its, k=len(its)) for _ in range(5000)]
    m = {a: {i: (sum(R[a][i]["kl"]), len(R[a][i]["kl"])) for i in its} for a in ARMS}
    mean = lambda a, t: sum(m[a][i][0] for i in t) / sum(m[a][i][1] for i in t)
    for a in ARMS:
        kl = sorted(k for i in its for k in R[a][i]["kl"]); d = sorted(mean(a, t) - mean("fp8", t) for t in draws); hi = d[4874]
        print("  %-5s KL %.5f p90 %.4f p99 %.4f | top token the same %.2f%% | nll %.4f | added %+.5f [%+.5f, %+.5f]" % (a, mean(a, its), kl[int(.9 * N)], kl[int(.99 * N)], 100 * sum(sum(R[a][i]["top1"]) for i in its) / N, sum(sum(R[a][i]["nll"]) for i in its) / N, mean(a, its) - mean("fp8", its), d[125], hi))
        ok[a] &= hi <= 0.0016
print("PASS:", [a for a in ("v3", "v3h", "v4") if ok[a]] or "none")

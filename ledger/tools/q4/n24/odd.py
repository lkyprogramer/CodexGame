"""X against A on the hold requests of the sessions the draft never saw, and on the others. usage: odd.py <dir> <mask.json> <A> <X>"""
import json, random, sys
d, m, a, x = sys.argv[1], json.load(open(sys.argv[2])), sys.argv[3], sys.argv[4]
rd = lambda n: [i["data"] for i in map(json.loads, open(f"{d}/{n}_dset_requests.jsonl")) if i.get("event") == "request_end" and "decode_ms" in i["data"]]
A, X = rd(a), rd(x)
assert len(A) == len(X) == len(m), (len(A), len(X), len(m))
for name, keep in (("sessions not trained on", True), ("sessions trained on", False)):
    p = [(j["decode_ms"], j["worker_enqueued_tokens"], i["decode_ms"], i["worker_enqueued_tokens"]) for i, j, k in zip(A, X, m) if k == keep]
    q = lambda r: (sum(k[0] for k in r) / sum(k[1] for k in r)) / (sum(k[2] for k in r) / sum(k[3] for k in r))
    rnd = random.Random(1); b = sorted(q([p[rnd.randrange(len(p))] for _ in p]) for _ in range(1000))
    kept = lambda v: sum(i.get("accepted") or 0 for i, k in zip(v, m) if k == keep) / sum(i.get("rounds") or 0 for i, k in zip(v, m) if k == keep)
    print(f"{name}: requests {len(p)}, ms a token {x} / {a} {q(p):.4f} ({b[25]:.4f} to {b[974]:.4f}), kept a round {kept(A):.4f} -> {kept(X):.4f}")

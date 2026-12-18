import json, statistics, sys
# first-token ms and per-request decode ms/token percentiles per run (aggregates only)
for o in sys.argv[1:]:
    f, r = [], []
    for l in open(o + "/requests.jsonl"):
        x = json.loads(l)
        if x["event"] != "request_end":
            continue
        d = x["data"]
        f.append(d["first_ms"] or 0)
        n = len(d.get("tokens") or [])
        if n > 32 and d["decode_ms"]:
            r.append(d["decode_ms"] / (n - 1))
    f.sort(); r.sort()
    q = lambda v, p: v[min(len(v) - 1, int(len(v) * p))]
    print("%-10s requests %4d first token ms median %6.0f p90 %6.0f max %6.0f | decode ms/token (requests over 32 tokens) p10 %.2f median %.2f p90 %.2f" % (
        o.rstrip("/").split("/")[-1], len(f), q(f, 0.5), q(f, 0.9), f[-1], q(r, 0.1), q(r, 0.5), q(r, 0.9)))

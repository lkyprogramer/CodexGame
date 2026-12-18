import collections, json, statistics, sys
# verify+commit us by (source, accepted, width) and lookup propose_us tail, from one lab run's request log
by = collections.defaultdict(list)
pu = []
for l in open(sys.argv[1] + "/requests.jsonl"):
    x = json.loads(l)
    if x["event"] != "request_end":
        continue
    for r in x["data"].get("round_log") or []:
        lk = len(r) > 6 and r[6] == 1
        by[("lookup" if lk else "dflash2", r[2], len(r[1]) + 1)].append(r[5])
        if lk:
            pu.append(r[4])
for k in sorted(by):
    v = by[k]
    if len(v) >= 20:
        print("%-8s acc %d width %d: rounds %5d verify+commit median %6.0f us" % (k[0], k[1], k[2], len(v), statistics.median(v)))
pu.sort()
if pu:
    print("lookup propose us: median %d p99 %d max %d, rounds over 1 ms %d" % (pu[len(pu) // 2], pu[int(len(pu) * 0.99)], pu[-1], sum(1 for p in pu if p > 1000)))

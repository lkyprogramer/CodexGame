import csv, sys, re, collections, json
BW = 945.9e9
SC = {"Mbyte": 1e6, "Kbyte": 1e3, "Gbyte": 1e9, "byte": 1, "msecond": 1e-3, "usecond": 1e-6, "nsecond": 1e-9}
rows = list(csv.reader(open(sys.argv[1]))); h = rows[0]; u = rows[1]
i = {k: h.index(k) for k in ("Kernel Name", "gpu__time_duration.sum", "dram__bytes_read.sum", "dram__bytes_write.sum")}
f = lambda r, k: float(r[i[k]].replace(",", "") or 0) * SC.get(u[i[k]], 1)
ks = [(re.sub(r"[<(].*", "", r[i["Kernel Name"]]), f(r, "gpu__time_duration.sum"), f(r, "dram__bytes_read.sum") + f(r, "dram__bytes_write.sum")) for r in rows[2:]]
names = [k[0] for k in ks]; pos = [j for j, n in enumerate(names) if n == "astral_gemv_nvfp4_tc"]
steps = [(pos[j - 1] + 1, pos[j] + 1) for j in range(len(pos) - 4, len(pos))]
k = len(steps); agg = collections.defaultdict(lambda: [0.0, 0.0, 0])
for a, b in steps:
    for n, t, by in ks[a:b]:
        g = agg[n]; g[0] += t; g[1] += by; g[2] += 1
lo = [(n, g[2] // k, round(g[0] / k * 1e3, 3), round(g[1] / k / 1e6, 1)) for n, g in agg.items() if n != "astral_q4_read_ahead" and g[1] / g[0] < 200e9]
lo.sort(key=lambda x: -x[2])
print(json.dumps({"steps": k, "launches_per_step": sum(g[2] for g in agg.values()) // k, "lowbw_ms": round(sum(x[2] for x in lo), 3), "lowbw_n": sum(x[1] for x in lo), "lowbw_MB": round(sum(x[3] for x in lo), 1), "lowbw_top": lo[:15]}))

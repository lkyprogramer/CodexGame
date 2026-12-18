import csv, sys, re, collections, json
BW = 945.9e9
SC = {"Mbyte": 1e6, "Kbyte": 1e3, "Gbyte": 1e9, "byte": 1, "msecond": 1e-3, "usecond": 1e-6, "nsecond": 1e-9}
def load(p):
    rows = list(csv.reader(open(p))); h = rows[0]; u = rows[1]
    i = {k: h.index(k) for k in ("Kernel Name", "gpu__time_duration.sum", "dram__bytes_read.sum", "dram__bytes_write.sum")}
    f = lambda r, k: float(r[i[k]].replace(",", "") or 0) * SC.get(u[i[k]], 1)
    return [(re.sub(r"[<(].*", "", r[i["Kernel Name"]]), f(r, "gpu__time_duration.sum"), f(r, "dram__bytes_read.sum") + f(r, "dram__bytes_write.sum")) for r in rows[2:]]
def cat(n):
    n = n.lower()
    for k, pat in [("gdn", r"gdn"), ("hc", r"_hc_"), ("experts", r"iq3|iq2|iq4|moe|expert"), ("router", r"router|topk"), ("attn+idx", r"attn|idx|kv"), ("head", r"nvfp4|argmax|head|dsp"), ("dense q6/q8/bf16", r"gemv|gemm|mma")]:
        if re.search(pat, n): return k
    return "other"
out = {}
for f in sys.argv[1:]:
    ks = load(f); names = [k[0] for k in ks]
    pos = [j for j, n in enumerate(names) if n == "astral_gemv_nvfp4_tc"]
    segs = [(pos[j - 1] + 1, pos[j] + 1) for j in range(1, len(pos))]
    res = {"total_kernels": len(ks), "head_positions": len(pos), "seg_lens": [b - a for a, b in segs][-12:]}
    L = collections.Counter(b - a for a, b in segs[-8:]).most_common(1)[0][0] if segs else 0
    steps = [s for s in segs if s[1] - s[0] == L][-4:]
    res["kernels_per_step"] = L; res["steps"] = len(steps)
    if steps:
        k = len(steps); per = collections.defaultdict(lambda: [0.0, 0.0, 0.0]); agg = collections.defaultdict(lambda: [0.0, 0.0, 0])
        T = B = 0
        for a, b in steps:
            for n, t, by in ks[a:b]:
                c = per[cat(n)]; c[0] += t; c[1] += by; c[2] += max(0, t - by / BW); T += t; B += by
                g = agg[n]; g[0] += t; g[1] += by; g[2] += 1
        res.update(step_ms=round(T / k * 1e3, 3), step_GB=round(B / k / 1e9, 3), floor_ms=round(B / k / BW * 1e3, 3), eff_pct=round(100 * B / BW / T, 1))
        res["by_cat"] = [(c, round(v[0] / k * 1e3, 3), round(v[1] / k / 1e9, 3), round(v[2] / k * 1e3, 3), round(v[1] / v[0] / 1e9) if v[0] else 0) for c, v in sorted(per.items(), key=lambda x: -x[1][2])]
        res["top"] = [(n, g[2] // k, round(g[0] / k * 1e3, 3), round(g[1] / k / 1e9, 3), round(max(0, g[0] - g[1] / BW) / k * 1e3, 3)) for n, g in sorted(agg.items(), key=lambda x: -(x[1][0] - x[1][1] / BW))[:12]]
    out[f.split("/")[-1]] = res
print(json.dumps(out))

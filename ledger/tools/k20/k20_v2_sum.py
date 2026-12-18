"""K20 v2 summary: python3 -I k20_v2_sum.py results/req.txt [kernel csv directory]. Stdlib only."""
import collections, csv, re, statistics as st, sys
D = collections.defaultdict(list)
for line in open(sys.argv[1]):
    m = re.match(r"(\d+) (off|on) (\d+) (\d+) rc=(\d+) prompt \d+ tok in ([\d.]+) s; decode (\d+) tok at ([\d.]+) tok/s marker=(\d+) tok=(\w+)", line)
    if not m:
        raise SystemExit("bad line: " + line)
    if m[5] != "0":
        raise SystemExit("nonzero rc: " + line)
    rnd, arm, L, n = int(m[1]), m[2], int(m[3]), int(m[4])
    t = float(m[6]) + int(m[7]) / float(m[8])
    D[(L, n)].append(dict(rnd=rnd, arm=arm, prompt=float(m[6]), tps=float(m[8]), req=t, marker=int(m[9]), tok=m[10]))
for (L, n), rows in sorted(D.items()):
    toks = {r["tok"] for r in rows}
    marks = {r["arm"]: {x["marker"] for x in rows if x["arm"] == r["arm"]} for r in rows}
    off = [r["req"] for r in rows if r["arm"] == "off"]
    on = [r["req"] for r in rows if r["arm"] == "on"]
    gain = st.median(off) - st.median(on)
    spread = max(max(off) - min(off), max(on) - min(on))
    tps_off, tps_on = st.median([r["tps"] for r in rows if r["arm"] == "off"]), st.median([r["tps"] for r in rows if r["arm"] == "on"])
    print(f"{L} n {n}: tokens equal {len(toks) == 1} | marker off {marks['off']} on {marks['on']} | decode {tps_off} -> {tps_on} tok/s ({100*(tps_on/tps_off-1):+.2f}%) | "
          f"request median {st.median(off):.3f} -> {st.median(on):.3f} s, gain {gain:+.3f} s ({100*gain/st.median(off):+.2f}%) vs larger spread {spread:.3f} s -> {'beyond' if gain > spread else 'within'} noise")
if len(sys.argv) > 2:
    import glob, os
    for f in sorted(glob.glob(os.path.join(sys.argv[2], "ns_*_cuda_gpu_kern_sum.csv"))):
        for r in csv.DictReader(open(f)):
            if r["Name"].startswith("astral_ink_attn_split") and "kv8" in r["Name"]:
                print(f"{os.path.basename(f)}: {r['Name']} instances {r['Instances']} avg {float(r['Avg (ns)'])/1000:.1f} us")

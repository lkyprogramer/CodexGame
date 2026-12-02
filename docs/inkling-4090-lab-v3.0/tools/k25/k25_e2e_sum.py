"""K25 step 1b summary: python3 -I k25_e2e_sum.py <run dir>. Stdlib only. Prints each gate and the verdict; exit 0 only on KEEP."""
import collections, csv, glob, os, re, statistics as st, sys
O = sys.argv[1]
ok = True
ident = open(os.path.join(O, "ident.txt")).read()
lines = [l for l in ident.splitlines() if l.startswith(("diff ", "sha "))]
if len(lines) != 4 or any(not re.search(r"rc=0 marker=[1-9]", l) for l in lines):
    ok = False
print("ident+sha:", "PASS" if len(lines) == 4 and all(re.search(r"rc=0 marker=[1-9]", l) for l in lines) else "FAIL")
for l in lines:
    print("  " + l)
D = collections.defaultdict(list)
for line in open(os.path.join(O, "req.txt")):
    m = re.match(r"(\d+) (off|on) (\d+) (\d+) rc=(\d+) prompt \d+ tok in ([\d.]+) s; decode (\d+) tok at ([\d.]+) tok/s marker=(\d+) tok=(\w+)", line)
    if not m or m[5] != "0":
        print("bad or failed line: " + line.strip())
        ok = False
        continue
    D[int(m[3])].append(dict(rnd=int(m[1]), arm=m[2], tps=float(m[8]), marker=int(m[9]), tok=m[10]))
for L in (1024, 65536):
    rows = D.get(L, [])
    off = [r["tps"] for r in rows if r["arm"] == "off"]
    on = [r["tps"] for r in rows if r["arm"] == "on"]
    if len(off) != 3 or len(on) != 3:
        print(f"{L}: missing rounds")
        ok = False
        continue
    toks = len({r["tok"] for r in rows}) == 1
    marks = all(r["marker"] >= 1 for r in rows if r["arm"] == "on") and all(r["marker"] == 0 for r in rows if r["arm"] == "off")
    gain = st.median(on) - st.median(off)
    spread = max(max(off) - min(off), max(on) - min(on))
    good = toks and marks and gain > spread
    ok &= good
    print(f"{L} n 1024: tokens equal {toks} | markers {marks} | decode off {sorted(off)} on {sorted(on)} tok/s | median {st.median(off):.2f} -> {st.median(on):.2f} "
          f"({100 * gain / st.median(off):+.2f}%), gain {gain:.2f} vs larger spread {spread:.2f} -> {'PASS' if good else 'FAIL'}")
for f in sorted(glob.glob(os.path.join(O, "ns_1024_*_cuda_gpu_kern_sum.csv"))):
    for r in csv.DictReader(open(f)):
        if r["Name"].startswith("astral_gemm_nvfp4_items") or r["Name"].startswith("astral_gemm_q8_0_items"):
            print(f"{os.path.basename(f)}: {r['Name']} instances {r['Instances']} avg {float(r['Avg (ns)']) / 1000:.2f} us total {float(r['Total Time (ns)']) / 1e6:.2f} ms")
print("verdict:", "KEEP" if ok else "NO_BENEFIT")
sys.exit(0 if ok else 1)

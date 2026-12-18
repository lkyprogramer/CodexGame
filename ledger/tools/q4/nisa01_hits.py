#!/usr/bin/env python3
"""LQ-F03 / NISA-01, second half (v3.0.200): which kernel symbols a Qwen4 request launches, from an nsys CUDA trace, checked
against the artifact manifest of the same binary (nisa01_manifest.py).
Gates: the manifest says PASS and names this binary (sha256); the trace launched at least one kernel; every launched
kernel name is a function of the manifest's target-SM code (no machine code outside the manifest).
Report only: launches and GPU time per symbol and module; symbols the Q4 launchers request that this request did not hit.
usage: nisa01_hits.py MANIFEST_JSON KERN_SUM_CSV BINARY [--out FILE]; prints json, then PASS / FAIL.
"""
import csv, hashlib, json, os, sys


def sha_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 22), b""):
            h.update(b)
    return h.hexdigest()


def kernels(path):
    """[(name, instances, total ns)] from nsys stats cuda_gpu_kern_sum csv (header row with Name and Instances)."""
    with open(path, newline="") as f:
        rows = list(csv.reader(f))
    for i, r in enumerate(rows):
        if "Name" in r and "Instances" in r:
            h = {k: j for j, k in enumerate(r)}
            tot = h.get("Total Time (ns)")
            return [(x[h["Name"]], int(x[h["Instances"]]), int(float(x[tot])) if tot is not None else 0) for x in rows[i + 1:] if len(x) == len(r)]
    raise ValueError("%s: no header with Name and Instances" % path)


def check(manifest_path, csv_path, binary):
    res = {"errors": []}
    with open(manifest_path) as f:
        man = json.load(f)
    if man.get("verdict") != "PASS":
        res["errors"].append("manifest verdict %r" % man.get("verdict"))
    if man.get("binary_sha256") != sha_file(binary):
        res["errors"].append("manifest names another binary")
    owner = {}
    for m, mod in man.get("modules", {}).items():
        for fn in mod.get("functions", {}):
            owner.setdefault(fn, []).append(m)
    try:
        ks = kernels(csv_path)
    except (OSError, ValueError) as e:
        res["errors"].append(repr(e))
        ks = []
    if not ks:
        res["errors"].append("no kernel launches in the trace")
    unknown = [n for n, _, _ in ks if n not in owner]
    if unknown:
        res["errors"].append("launched kernels outside the manifest: %s" % unknown)
    hits = {n: {"modules": owner.get(n, []), "instances": c, "total_ns": t} for n, c, t in ks}
    res["hits"] = hits
    res["by_module"] = {}
    for n, h in hits.items():
        for m in h["modules"]:
            d = res["by_module"].setdefault(m, {"symbols": 0, "instances": 0, "total_ns": 0})
            d["symbols"] += 1
            d["instances"] += h["instances"]
            d["total_ns"] += h["total_ns"]
    q4mods = {"qwen4", "qwen", "gemv"}
    res["q4_module_symbols_not_hit"] = sorted("%s.%s" % (m, fn) for m in q4mods for fn in man.get("modules", {}).get(m, {}).get("functions", {}) if fn not in hits)
    res["binary_sha256"] = man.get("binary_sha256")
    res["verdict"] = "PASS" if not res["errors"] else "FAIL"
    return res


def main():
    args = sys.argv[1:]
    out = None
    if "--out" in args:
        i = args.index("--out")
        out = args[i + 1]
        del args[i:i + 2]
    res = check(*args[:3])
    text = json.dumps(res, indent=1, sort_keys=True)
    if out:
        tmp = out + ".tmp"
        with open(tmp, "w") as f:
            f.write(text + "\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, out)
    print(text)
    print(res["verdict"])
    return 0 if res["verdict"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())

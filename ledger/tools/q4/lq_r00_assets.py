#!/usr/bin/env python3
"""LQ-R00 asset check for a Looped-Qwen4 checkpoint or sidecar (safetensors), pure Python, no numpy.

usage: python3 -IB lq_r00_assets.py <out.json> <file.safetensors> [<file.safetensors> ...]

For every tensor: dtype, shape, element count, zero count, finite check, absmax, rms, mean. Reads one
tensor at a time (peak memory about two copies of the largest tensor). Prints a short summary per file:
LoRA "b" tensors that are not all zero, gate / gamma / norm ranges, and the file sha256.
"""
import array, hashlib, json, math, struct, sys

DT = {"F32": ("f", 4), "BF16": ("H", 2), "F16": ("e", 2), "I64": ("q", 8), "I32": ("i", 4)}


def floats(raw, dt):
    if dt == "F32":
        a = array.array("f"); a.frombytes(raw); return a
    if dt == "BF16":
        h = array.array("H"); h.frombytes(raw)
        u = array.array("I", (x << 16 for x in h))
        return memoryview(u.tobytes()).cast("f")
    if dt == "F16":
        return memoryview(raw).cast("e")
    fmt, _ = DT[dt]
    a = array.array(fmt); a.frombytes(raw); return a


def scan(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    out = {"file": path, "sha256": h.hexdigest(), "tensors": {}}
    with open(path, "rb") as f:
        n = struct.unpack("<Q", f.read(8))[0]
        hdr = json.loads(f.read(n))
        out["metadata"] = hdr.pop("__metadata__", None)
        base = 8 + n
        for name in sorted(hdr):
            t = hdr[name]
            s, e = t["data_offsets"]
            f.seek(base + s)
            v = floats(f.read(e - s), t["dtype"])
            cnt = len(v); z = 0; bad = 0; mx = 0.0; ss = 0.0; sm = 0.0
            for x in v:
                if x == 0:
                    z += 1
                elif not math.isfinite(x):
                    bad += 1; continue
                ax = abs(x)
                if ax > mx: mx = ax
                ss += x * x; sm += x
            out["tensors"][name] = {"dtype": t["dtype"], "shape": t["shape"], "n": cnt, "zeros": z, "nonfinite": bad,
                                    "absmax": mx, "rms": math.sqrt(ss / cnt) if cnt else 0.0, "mean": sm / cnt if cnt else 0.0}
    return out


def summary(r):
    t = r["tensors"]
    lines = [f"{r['file']}: {len(t)} tensors, {sum(x['n'] for x in t.values())} values, sha256 {r['sha256'][:16]}"]
    dts = {}
    for x in t.values():
        dts[x["dtype"]] = dts.get(x["dtype"], 0) + 1
    lines.append(f"  dtypes {dts}; nonfinite {sum(x['nonfinite'] for x in t.values())}")
    bs = [k for k in t if k.endswith(("lora_b", "lora_B", ".b", "_b.weight", "lora_b.weight", "B"))]
    nz = [k for k in bs if t[k]["zeros"] != t[k]["n"]]
    lines.append(f"  lora-b-like tensors {len(bs)}, not all zero {len(nz)}: {nz[:6]}")
    for k in sorted(t):
        if any(w in k for w in ("gate", "gs", "gm", "gamma", "kappa", "norm", "pass", "rem", "delta", "entry", "mix")) and "lora" not in k:
            x = t[k]
            lines.append(f"  {k} {x['dtype']} {x['shape']} absmax {x['absmax']:.4g} rms {x['rms']:.4g} mean {x['mean']:.4g} zeros {x['zeros']}/{x['n']}")
    return lines


def main():
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    res = [scan(p) for p in sys.argv[2:]]
    with open(sys.argv[1], "w") as f:
        json.dump(res, f, indent=1)
    for r in res:
        print("\n".join(summary(r)))


if __name__ == "__main__":
    main()

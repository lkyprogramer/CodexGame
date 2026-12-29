#!/usr/bin/env python3
"""B2: BF16 hyper-connection matrices as sign, 4 exponent bits and 7 mantissa bits of v * 2^s (f16 with bit 14 clear). CPU only. usage: b2_scan12.py <checkpoint dir>
Per matrix (s from its largest value) and per row: how many values are not exact in 12 bits, and how many of those the engine's own f16 rounding also changes."""
import glob, json, re, struct, sys
import numpy as np
tot = {}
for f in sorted(glob.glob(sys.argv[1] + "/*.safetensors")):
    b = open(f, "rb"); n = struct.unpack("<Q", b.read(8))[0]; h = json.loads(b.read(n))
    for k, v in h.items():
        if k == "__metadata__" or k.startswith("mtp.") or not re.search(r"input_mix_weight_(up|down)\.weight$", k): continue
        s = v["shape"]; u = np.fromfile(f, np.uint16, s[0] * s[1], offset=8 + n + v["data_offsets"][0]).reshape(s)
        e = ((u >> 7) & 255).astype(int); z = (u & 0x7fff) == 0
        top = e.max(); rtop = e.max(1, keepdims=True)          # value < 2^(e - 126); 12 bits hold exponents top - 14 .. top, exponent field 1..15
        bad = (e < top - 14) & ~z; rbad = (e < rtop - 14) & ~z
        f32 = (u.astype(np.uint32) << 16).view(np.float32); r16 = f32.astype(np.float16).astype(np.float32) != f32   # what the engine rounds now
        g = tot.setdefault(k.split("_")[-1].split(".")[0], []); g.append((u.size, int(bad.sum()), int(rbad.sum()), int((r16 & ~z).sum()), int((bad & ~r16).sum()), int(top) - 126, float(np.abs(f32[bad]).max()) if bad.any() else 0.0, int(z.sum())))
for g, v in tot.items():
    a = np.array(v, float); print(g, len(v), "matrices, values", int(a[:, 0].sum()), "not exact per matrix", int(a[:, 1].sum()), "per row", int(a[:, 2].sum()), "changed by the engine's f16", int(a[:, 3].sum()), "exact now but not in 12 bits", int(a[:, 4].sum()),
          "| matrices with none:", int((a[:, 1] == 0).sum()), "| exponent of the largest value", int(a[:, 5].min()), "to", int(a[:, 5].max()), "| largest value lost", a[:, 6].max(), "| zeros", int(a[:, 7].sum()))

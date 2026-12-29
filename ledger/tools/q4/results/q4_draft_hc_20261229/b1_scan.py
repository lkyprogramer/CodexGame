#!/usr/bin/env python3
"""B1: how far the BF16 hyper-connection matrices shrink without loss. CPU only. usage: b1_scan.py <checkpoint dir> <out.json>
A block is n values next to each other in a row: the largest exponent (8 bits), then for each value sign, mantissa (8 bits) and w bits of how far its exponent lies below the largest; the last code means
"stored apart" (its exponent in 8 bits, found by counting such codes before it from a 16-bit start in the block's header). Blocks are padded to 4 bytes. Every tensor is packed, unpacked and compared."""
import glob, json, re, struct, sys
import numpy as np
d, out = sys.argv[1:]; T = []
for f in sorted(glob.glob(d + "/*.safetensors")):
    b = open(f, "rb"); n = struct.unpack("<Q", b.read(8))[0]; h = json.loads(b.read(n))
    for k, v in h.items():
        if k != "__metadata__" and not k.startswith("mtp.") and re.search(r"input_mix_weight_(up|down)\.weight$", k): assert v["dtype"] == "BF16"; T.append((k, f, 8 + n + v["data_offsets"][0], v["shape"]))
def bits(x, w):  # [blocks, n] of w-bit values -> packed bits
    return np.unpackbits(x[..., None].astype(">u2").view(np.uint8).reshape(*x.shape, 2), axis=-1)[..., 16 - w:]
def pack(u, n, w):
    B = u.reshape(-1, n); e = (B >> 7) & 255; top = e.max(-1, keepdims=True); off = top - e; esc = off >= (1 << w) - 1; code = np.where(esc, (1 << w) - 1, off)
    low = ((B >> 15) << 7) | (B & 127)
    body = np.packbits(bits((low << w) | code, 8 + w).reshape(len(B), -1), axis=-1); pad = -(body.shape[1] + 3) % 4
    return top[:, 0].astype(np.uint8), body, e[esc].astype(np.uint8), esc.sum(-1), len(B) * (3 + body.shape[1] + pad) + int(esc.sum())
def unpack(top, body, esc, cnt, n, w):
    v = np.unpackbits(body, axis=-1)[:, : n * (8 + w)].reshape(len(body), n, 8 + w); x = (v * (1 << np.arange(7 + w, -1, -1))).sum(-1).astype(np.uint32)
    code = x & ((1 << w) - 1); low = x >> w; e = top[:, None].astype(np.int64) - code; m = code == (1 << w) - 1; assert (m.sum(-1) == cnt).all(); e[m] = esc
    return (((low >> 7) << 15) | (e.astype(np.uint32) << 7) | (low & 127)).astype(np.uint16)
R, tot = {}, {}
for k, f, at, s in T:
    u = np.fromfile(f, np.uint16, s[0] * s[1], offset=at).reshape(s).astype(np.uint32); r = {}
    p = np.bincount(((u >> 7) & 255).ravel(), minlength=256) / u.size; r["entropy_bits"] = round(float(-(p[p > 0] * np.log2(p[p > 0])).sum()) + 8, 3)
    for n in (32, 64, 128, 256):
        for w in (2, 3, 4):
            if s[1] % n: continue
            t, b, e, c, size = pack(u, n, w); assert (unpack(t, b, e, c, n, w).reshape(s) == u).all(), k
            r[f"{n}/{w}"] = round(size / (2 * u.size), 4)
    R[k] = r; g = tot.setdefault(k.split("_")[-1].split(".")[0], []); g.append(r)
json.dump(R, open(out, "w"), indent=0)
for g, v in tot.items():
    print(g, len(v), "tensors, every one unpacked to the same bits")
    for c in v[0]:
        x = sorted(r[c] for r in v); print("   %-12s mean %.4f min %.4f max %.4f" % (c, sum(x) / len(x), x[0], x[-1]))

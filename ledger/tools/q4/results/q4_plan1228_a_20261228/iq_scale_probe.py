#!/usr/bin/env python3
"""r28 item 9, first gate: how much of the routed experts' error a new block scale alone can take away, the codes unchanged.

Usage: iq_scale_probe.py <ista.gguf> <radixark dir> <out.json> [experts per matrix, 4]
Every block of 256 weights of the IQ2/IQ3 types is value = d * z with d the half in its first two bytes, so z is the block decoded
with d = 1. The reference is RadixArk's NVFP4 (about 0.087 from BF16 itself). Per matrix the squared error against it, relative to the
reference's square: as shipped, with d* = <z, w> / <z, z> rounded to the nearest half, and with d* fitted on the even weights of the block and
scored on the odd ones against d fitted nowhere (so that a gain made by fitting the reference's own noise shows). IQ1_M is left out."""
import json, os, struct, sys
import numpy as np
from gguf import GGUFReader
from gguf.quants import dequantize

GG, RA, OUT = sys.argv[1:4]
N = int(sys.argv[4]) if len(sys.argv) > 4 else 4
P = 'model.language_model.layers.'

class ST:
    def __init__(self, d):
        self.d = d
        self.wm = json.load(open(os.path.join(d, 'model.safetensors.index.json')))['weight_map']
        self.h = {}
    def has(self, name):
        return name in self.wm and os.path.exists(os.path.join(self.d, self.wm[name]))
    def get(self, name):
        f = os.path.join(self.d, self.wm[name])
        if f not in self.h:
            with open(f, 'rb') as fh:
                (n,) = struct.unpack('<Q', fh.read(8))
                self.h[f] = (8 + n, json.loads(fh.read(n)))
        base, hd = self.h[f]
        m = hd[name]
        a, b = m['data_offsets']
        raw = np.memmap(f, dtype=np.uint8, mode='r', offset=base + a, shape=(b - a,))
        return m['dtype'], m['shape'], raw

def bf16(raw, shape):
    u = np.frombuffer(raw, dtype=np.uint16).astype(np.uint32) << 16
    return u.view(np.float32).reshape(shape)

def f32(raw, shape):
    return np.frombuffer(raw, dtype=np.float32).reshape(shape)

E4M3 = np.zeros(256, np.float32)
for x in range(256):
    s, e, m = x >> 7, (x >> 3) & 15, x & 7
    v = (m / 8.0) * 2.0 ** -6 if e == 0 else (1 + m / 8.0) * 2.0 ** (e - 7)
    if e == 15 and m == 7:
        v = np.nan
    E4M3[x] = -v if s else v
E2M1 = np.array([0, .5, 1, 1.5, 2, 3, 4, 6, -0., -.5, -1, -1.5, -2, -3, -4, -6], np.float32)

def nvfp4(st, base, rows, k):
    _, _, w = st.get(base + '.weight')
    _, _, sc = st.get(base + '.weight_scale')
    _, _, s2 = st.get(base + '.weight_scale_2')
    w = np.asarray(w).reshape(rows, k // 2)
    v = np.empty((rows, k), np.float32)
    v[:, 0::2] = E2M1[w & 15]
    v[:, 1::2] = E2M1[w >> 4]
    s = E4M3[np.asarray(sc).reshape(rows, k // 16)]
    return (v.reshape(rows, k // 16, 16) * s[:, :, None]).reshape(rows, k) * np.frombuffer(np.asarray(s2).tobytes(), np.float32)[0]


r = GGUFReader(GG); T = {t.name: t for t in r.tensors}; ra = ST(RA); rng = np.random.default_rng(28); res = []
for L in range(40):
    for proj, rows, k in (('gate', 512, 2048), ('up', 512, 2048), ('down', 2048, 512)):
        t = T['blk.%d.ffn_%s_exps.weight' % (L, proj)]; ty = t.tensor_type.name
        if ty == 'IQ1_M': continue
        s = np.zeros(5)
        for e in rng.choice(256, N, replace=False):
            raw = np.array(np.asarray(t.data)[e]); n = raw.shape[-1] // (k // 256); b = raw.reshape(-1, n)
            d = b[:, :2].copy().view(np.float16).astype(np.float64)[:, 0]
            one = b.copy(); one[:, :2] = np.array([1.0], np.float16).view(np.uint8)
            z = dequantize(one.reshape(raw.shape), t.tensor_type).astype(np.float64).reshape(-1, 256)
            v = dequantize(raw, t.tensor_type).astype(np.float64).reshape(-1, 256)
            assert np.allclose(z * d[:, None], v, rtol=1e-5, atol=1e-9), (L, proj)
            w = nvfp4(ra, P + '%d.mlp.experts.%d.%s_proj' % (L, e, proj), rows, k).astype(np.float64).reshape(-1, 256)
            f = lambda i: np.maximum((z[:, i] * w[:, i]).sum(1) / np.maximum((z[:, i] ** 2).sum(1), 1e-30), 0)
            q = f(slice(None)).astype(np.float16).astype(np.float64); h = f(slice(0, None, 2)).astype(np.float16).astype(np.float64)
            o = slice(1, None, 2)
            s += [(w ** 2).sum(), ((v - w) ** 2).sum(), ((z * q[:, None] - w) ** 2).sum(), ((v[:, o] - w[:, o]) ** 2).sum(), ((z[:, o] * h[:, None] - w[:, o]) ** 2).sum()]
        res.append({'layer': L, 'proj': proj, 'type': ty, 'err2': s[1] / s[0], 'err2_refit': s[2] / s[0], 'gain': 1 - s[2] / s[1], 'gain_held_out': 1 - s[4] / s[3]})
json.dump(res, open(OUT, 'w'), indent=1)
for ty in sorted({x['type'] for x in res}):
    v = [x for x in res if x['type'] == ty]; m = lambda k: sum(x[k] for x in v) / len(v)
    print(ty, len(v), 'err2 %.5f refit %.5f gain %.4f held out %.4f, best held out %.4f' % (m('err2'), m('err2_refit'), m('gain'), m('gain_held_out'), max(x['gain_held_out'] for x in v)))

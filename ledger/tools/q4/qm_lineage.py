#!/usr/bin/env python3
"""Q4-17Q-00 lineage check (exploration): ISTA GSQ-RCO GGUF tensors against the official BF16 checkpoint and RadixArk NVFP4.

Usage: qm_lineage.py <ista.gguf> <radixark dir> <qwen bf16 dir> <out.json>
For layers whose BF16 experts are local, per expert e and projection: relative Frobenius error of the GGUF dequantisation
(gguf-py, llama.cpp's reference numpy decoders) and of RadixArk's NVFP4 against BF16, their cosine, and a negative control
(the GGUF expert against BF16 expert e+1). Anchors: router (F32 in the GGUF, BF16 in the checkpoints) and HC norms must be
equal; the shared expert (Q8_0 in the GGUF) must sit at Q8_0 error.
"""
import json, os, struct, sys
import numpy as np
from gguf import GGUFReader
from gguf.quants import dequantize

GG, RA, BF, OUT = sys.argv[1:5]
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

def rel(a, w):
    return float(np.linalg.norm((a - w).ravel()) / np.linalg.norm(w.ravel()))

def cos(a, b):
    a, b = a.ravel().astype(np.float64), b.ravel().astype(np.float64)
    return float(a @ b / np.sqrt((a @ a) * (b @ b)))

r = GGUFReader(GG)
T = {t.name: t for t in r.tensors}
ra, bf = ST(RA), ST(BF)

def gg(name, e=None):
    t = T[name]
    raw = np.asarray(t.data)
    if e is not None:
        raw = raw[e]
    return dequantize(raw, t.tensor_type).astype(np.float32), t.tensor_type.name

res = {'gguf': GG, 'layers': {}}
for L in (0, 1, 2, 39):
    lay = {}
    gu_name, dn_name = P + '%d.mlp.experts.gate_up_proj' % L, P + '%d.mlp.experts.down_proj' % L
    # anchors
    for gname, bname, kind in (('blk.%d.ffn_gate_inp.weight' % L, P + '%d.mlp.gate.weight' % L, 'equal'),
                               ('blk.%d.hc_ffn_norm.weight' % L, P + '%d.mlp_hyper_connection.hc_norm.weight' % L, 'equal'),
                               ('blk.%d.hc_attn_norm.weight' % L, P + '%d.attn_hyper_connection.hc_norm.weight' % L, 'equal'),
                               ('blk.%d.ffn_gate_shexp.weight' % L, P + '%d.mlp.shared_expert.gate_proj.weight' % L, 'q8'),
                               ('blk.%d.ffn_down_shexp.weight' % L, P + '%d.mlp.shared_expert.down_proj.weight' % L, 'q8')):
        if gname not in T:
            lay[gname] = 'not in gguf'; continue
        for src, st in (('bf16', bf), ('radixark', ra)):
            if not st.has(bname):
                lay['%s vs %s' % (gname, src)] = 'not local'; continue
            dt, shp, raw = st.get(bname)
            w = bf16(raw, shp) if dt == 'BF16' else f32(raw, shp)
            a, ty = gg(gname)
            a = a.reshape(w.shape)
            d = {'type': ty, 'src_dtype': dt, 'shape': shp, 'max_abs_diff': float(np.max(np.abs(a - w))), 'rel': rel(a, w),
                 'diff_vs_1plus': float(np.max(np.abs(a - (1 + w)))) if kind == 'equal' else None}
            lay['%s vs %s' % (gname, src)] = d
    # experts
    if bf.has(gu_name) and bf.has(dn_name):
        _, gshape, graw = bf.get(gu_name)
        _, dshape, draw = bf.get(dn_name)
        ne, two_i, h = gshape
        G = np.asarray(graw).reshape(ne, two_i * h * 2)
        D = np.asarray(draw).reshape(ne, dshape[1] * dshape[2] * 2)
        ex = []
        for e in (0, 1, 100, 255):
            wgu = bf16(G[e], (two_i, h)); wdn = bf16(D[e], (dshape[1], dshape[2]))
            wneg = bf16(G[(e + 1) % ne], (two_i, h))
            inter = two_i // 2
            row = {'expert': e}
            for proj, gname, w, wn, rows, k in (('gate', 'blk.%d.ffn_gate_exps.weight' % L, wgu[:inter], wneg[:inter], inter, h),
                                                ('up', 'blk.%d.ffn_up_exps.weight' % L, wgu[inter:], wneg[inter:], inter, h),
                                                ('down', 'blk.%d.ffn_down_exps.weight' % L, wdn, None, h, inter)):
                a, ty = gg(gname, e)
                nv = nvfp4(ra, P + '%d.mlp.experts.%d.%s_proj' % (L, e, proj), rows, k)
                row[proj] = {'type': ty, 'rel_iq_bf16': rel(a, w), 'rel_nvfp4_bf16': rel(nv, w), 'cos_iq_nvfp4': cos(a, nv),
                             'cos_iq_bf16': cos(a, w), 'neg_cos_iq_bf16_next_expert': cos(a, wn) if wn is not None else None,
                             'rel_iq_bf16_gate_up_swapped': rel(a, wgu[inter:] if proj == 'gate' else wgu[:inter]) if proj != 'down' else None}
            ex.append(row)
        lay['experts'] = ex
    res['layers'][L] = lay
json.dump(res, open(OUT, 'w'), indent=1)
for L, lay in res['layers'].items():
    print('layer', L)
    for k, v in lay.items():
        if k == 'experts':
            for row in v:
                print('  expert', row['expert'], ' '.join('%s[%s] iq %.4f nv %.4f cos %.4f neg %s' % (p, row[p]['type'], row[p]['rel_iq_bf16'], row[p]['rel_nvfp4_bf16'], row[p]['cos_iq_nvfp4'],
                      '%.3f' % row[p]['neg_cos_iq_bf16_next_expert'] if row[p]['neg_cos_iq_bf16_next_expert'] is not None else '-') for p in ('gate', 'up', 'down')))
        else:
            print('  ', k, json.dumps(v) if not isinstance(v, str) else v)

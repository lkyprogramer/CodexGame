#!/usr/bin/env python3
"""Copies of the base GGUF with the five attention output projections edited and stored in Q8_0 again (same tensors, same sizes; nothing else changes).

usage: patch.py <base.gguf> <out dir>     writes stock.gguf (a link to the base), edit.gguf, control.gguf and manifest.json

A stored weight sits exactly on its block's grid, so rounding W + d plainly loses the part of d below half a step (layer 0: 44 %). Here each row's rounding is then nudged, one step at a
time where it costs least, until the row's change along the adapter's input direction a is right: a . (W' - W) = b_i |a|^2. Block scales stay those of the plain rounding.
"""
import hashlib, json, os, shutil, sys
import numpy as np
from gguf import GGUFReader
base, out = sys.argv[1], sys.argv[2]; os.makedirs(out, exist_ok=True); H = os.path.dirname(os.path.abspath(__file__))
R = GGUFReader(base); T = {t.name: t for t in R.tensors if t.name.endswith('attn_output.weight')}

def unpack(raw, rows, k):
    b = np.frombuffer(raw, np.uint8).reshape(rows, k // 32, 34)
    return b[..., :2].copy().view(np.float16)[..., 0].astype(np.float32), b[..., 2:].copy().view(np.int8).astype(np.int32)

def pack(s, q):
    r = np.empty(q.shape[:2] + (34,), np.uint8); r[..., :2] = s.astype(np.float16)[..., None].view(np.uint8).reshape(q.shape[:2] + (2,)); r[..., 2:] = q.astype(np.int8).view(np.uint8); return r.tobytes()

def edit(raw, rows, k, a, b):
    s0, q0 = unpack(raw, rows, k); W = (q0 * s0[..., None]).reshape(rows, k); d = np.outer(b, a); X = (W + d).reshape(rows, k // 32, 32)
    # Keep a block's scale while its values fit, so what the edit does not touch keeps its bits.
    s = s0.copy(); need = np.abs(X).max(-1); grow = need > 127.49 * np.abs(s0); s[grow] = (need[grow] / 127).astype(np.float16).astype(np.float32)
    st = np.where(s == 0, 1, s)[..., None]; y = X / st; q = np.clip(np.rint(y), -127, 127).astype(np.int32); step = np.broadcast_to(st, y.shape).reshape(rows, k)
    y, q = y.reshape(rows, k), q.reshape(rows, k); want = b * float(a @ a)
    for i in range(rows):
        left = want[i] - float(a @ (q[i] * step[i] - W[i])); up = np.sign(left) * np.sign(a) * np.sign(step[i]); gain = np.abs(a * step[i])
        # cost of the step in squared error: (r + up)^2 - r^2 with r = q - y, taken per unit of what it gives along a
        r = q[i] - y[i]; cost = (1 + 2 * r * up) * step[i] ** 2 / np.maximum(gain, 1e-30); cost[(np.abs(q[i] + up) > 127) | (up == 0)] = np.inf
        o = np.argsort(cost); c = np.cumsum(gain[o]); n = int(np.searchsorted(c, abs(left)))
        if n and np.isfinite(cost[o[n - 1]]): q[i, o[:n]] += up[o[:n]].astype(np.int32)
    q = q.reshape(rows, k // 32, 32); return pack(s, q), W, (q * s[..., None]).reshape(rows, k) - W, d

man = {'base': os.path.basename(base), 'tensors': {}}
for name, ad in (('edit', 'thinkingless_lora'), ('control', 'thinkingless_control')):
    r = GGUFReader('%s/adapters/%s.gguf' % (H, ad)); alpha = float(r.fields['adapter.lora.alpha'].parts[-1][0]); A = {t.name: np.array(t.data, np.float64).reshape(-1) for t in r.tensors}
    f = '%s/%s.gguf' % (out, name); shutil.copyfile(base, f)
    with open(f, 'r+b') as h:
        for k in sorted({x.rsplit('.lora_', 1)[0] for x in A}):
            t = T[k]; assert t.tensor_type.name == 'Q8_0'; kk, rows = (int(x) for x in t.shape); raw = t.data.tobytes(); assert len(raw) == rows * kk // 32 * 34
            a, b = A[k + '.lora_a'], alpha * A[k + '.lora_b']; assert len(a) == kk and len(b) == rows
            new, W, got, d = edit(raw, rows, kk, a, b); assert len(new) == len(raw)
            h.seek(int(t.data_offset)); assert h.read(len(raw)) == raw; h.seek(int(t.data_offset)); h.write(new)
            u = a / np.linalg.norm(a); e = got - d
            man['tensors']['%s %s' % (name, k)] = m = dict(norm=round(float(np.linalg.norm(d)), 4), cos=round(float((got * d).sum() / np.linalg.norm(got) / np.linalg.norm(d)), 4), gain=round(float((got * d).sum() / (d * d).sum()), 4),
                along_a=round(float(np.linalg.norm(got @ u - d @ u) / np.linalg.norm(d @ u)), 5), noise=round(float(np.linalg.norm(e)), 4), sha256=hashlib.sha256(new).hexdigest()[:16], old=hashlib.sha256(raw).hexdigest()[:16]); print(name, k, m, flush=True)
json.dump(man, open(out + '/manifest.json', 'w'), indent=1)

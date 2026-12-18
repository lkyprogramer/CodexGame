#!/usr/bin/env python3
"""T52 LPW02: per-layer input VJP of whole decoder layers (attention, messages, conv, MoE) on real inputs and real
upstream gradients: the bf16 layer against the same layer in FP32 (params cast in place; the packed experts are shared
and were checked separately against an FP32 dense reference in `realvjp`). usage: lpw02_layervjp.py MODEL IDS.json
Gates fixed on 2026-12-01 before the first run: for every checked (layer, visit): rel(bf16, FP32) <= 0.1 and cosine >= 0.995.
Layers: 0 (sliding), 5 (full), 6 and 11 (core), 17 (last core), 18, 20 and 23 (coda); core layers at visits 1 and 3.
"""
import json
import sys

import torch
import torch.nn.functional as F

import lpw_model as L

PATH, IDS = sys.argv[1], sys.argv[2]
TARGET = {0: [1], 5: [1], 6: [1, 3], 11: [1], 17: [1, 3], 18: [1], 20: [1], 23: [1]}
TOL_REL, TOL_COS = 0.1, 0.995


def to_float(obj):
    if torch.is_tensor(obj):
        return obj.float() if obj.is_floating_point() else obj
    if isinstance(obj, (list, tuple)):
        return type(obj)(to_float(o) for o in obj)
    if isinstance(obj, dict):
        return {k: to_float(v) for k, v in obj.items()}
    return obj


def clone(obj):
    if torch.is_tensor(obj):
        return obj.detach().clone()
    if isinstance(obj, (list, tuple)):
        return type(obj)(clone(o) for o in obj)
    if isinstance(obj, dict):
        return {k: clone(v) for k, v in obj.items()}
    return obj


def call(layer, args, kw):
    out = layer(*args, **kw)
    return out[0] if isinstance(out, tuple) else out


ids_all = json.load(open(IDS))
ids_all = ids_all if isinstance(ids_all[0], int) else [t for row in ids_all for t in row]
ids = torch.tensor(ids_all[:64], device="cuda")[None]
torch.manual_seed(20261201)
model = L.load_text_model(PATH)
params = L.attach_lora(model)
for p in params:
    with torch.no_grad():
        if p.shape[0] != 8:
            p.normal_(0, 1e-3)
model.train()
model.enable_input_require_grads()  # layers 0-5 are below the LoRA layers; without this they carry no gradient at all
store, counts, grads, handles = {}, {}, {}, []


def make_pre(i):
    def pre(module, args, kw):
        counts[i] = counts.get(i, 0) + 1
        if counts[i] in TARGET[i]:
            store[(i, counts[i])] = (clone(args), clone(kw))
    return pre


def make_post(i):
    def post(module, args, kw, out):
        n = counts[i]
        if n in TARGET[i]:
            y = out[0] if isinstance(out, tuple) else out
            y.register_hook(lambda g, key=(i, n): grads.__setitem__(key, g.detach().clone()))
    return post


for i in TARGET:
    handles.append(model.model.layers[i].register_forward_pre_hook(make_pre(i), with_kwargs=True))
    handles.append(model.model.layers[i].register_forward_hook(make_post(i), with_kwargs=True))
loss = L.chunked_loss(model, L.forward_hidden(model, ids), ids)
loss.backward()
for h in handles:
    h.remove()
print("loss %.5f, captured %d of %d, gradients %d" % (float(loss), len(store), sum(len(v) for v in TARGET.values()), len(grads)))
bad = []
for (i, n), (args, kw) in sorted(store.items()):
    dy = grads[(i, n)]
    layer = model.model.layers[i]
    x = args[0]
    xb = x.detach().clone().requires_grad_(True)
    with torch.enable_grad():
        y = call(layer, (xb,) + tuple(args[1:]), kw)
        (gb,) = torch.autograd.grad((y.float() * dy.float()).sum(), xb)
    orig = [(p, p.dtype) for p in layer.parameters()]
    for p, _ in orig:
        p.data = p.data.float()
    xf = x.detach().float().clone().requires_grad_(True)
    with torch.enable_grad():
        y = call(layer, (xf,) + tuple(to_float(a) for a in args[1:]), to_float(kw))
        (gf,) = torch.autograd.grad((y.float() * dy.float()).sum(), xf)
    for p, dt in orig:
        p.data = p.data.to(dt)
    rel = float((gb.float() - gf).norm() / gf.norm())
    cos = float(F.cosine_similarity(gb.float().reshape(-1), gf.reshape(-1), 0))
    ok = rel <= TOL_REL and cos >= TOL_COS
    if not ok:
        bad.append((i, n))
    print("layer %2d visit %d (%s, %s): rel %.4f cosine %.5f %s" %
          (i, n, type(layer).__name__, "experts", rel, cos, "PASS" if ok else "FAIL"), flush=True)
print("LAYERVJP", "PASS" if not bad and len(store) == sum(len(v) for v in TARGET.values()) else "FAIL %s" % bad)
sys.exit(0 if not bad and len(store) == sum(len(v) for v in TARGET.values()) else 1)

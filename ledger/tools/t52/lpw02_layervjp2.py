#!/usr/bin/env python3
"""T52 LPW02 gap 5: per-layer VJP of whole decoder layers for EVERY floating tensor input (hidden_states, block_states,
messages), bf16 layer against the same layer in FP32 (params cast in place, as in lpw02_layervjp.py), real inputs and
real upstream gradients. Also a measurement for layer 6 visit 1: the packed experts computed in FP32 inside the bf16
layer (does the 0.063 of layervjp come from bf16 rounding of the experts?). usage: lpw02_layervjp2.py MODEL IDS.json
Gates (gaps_contract.json, committed before the first run): every input with a non-zero gradient: rel <= 0.1, cosine >= 0.995
(the same as layervjp); inputs whose gradient is exactly zero are reported as NOT TESTED.
"""
import json
import sys

import torch
import torch.nn.functional as F

import lpw_model as L
# copied from lpw02_layervjp.py (that file runs at import time, so it cannot be imported)
TARGET = {0: [1], 5: [1], 6: [1, 3], 11: [1], 17: [1, 3], 18: [1], 20: [1], 23: [1]}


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

PATH, IDS = sys.argv[1], sys.argv[2]
TOL_REL, TOL_COS = 0.1, 0.995
NAMES = ("hidden_states", "block_states", "messages")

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
model.enable_input_require_grads()
store, counts, grads = {}, {}, {}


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


handles = []
for i in TARGET:
    handles.append(model.model.layers[i].register_forward_pre_hook(make_pre(i), with_kwargs=True))
    handles.append(model.model.layers[i].register_forward_hook(make_post(i), with_kwargs=True))
loss = L.chunked_loss(model, L.forward_hidden(model, ids), ids)
loss.backward()
for h in handles:
    h.remove()
print("loss %.5f, captured %d of %d, gradients %d" % (float(loss), len(store), sum(len(v) for v in TARGET.values()), len(grads)))


def call(layer, args, kw):
    out = layer(*args, **kw)
    return out[0] if isinstance(out, tuple) else out


def vjp(layer, args, kw, idx, dy, cast):
    """Gradient of sum(out * dy) to input idx; cast=None (bf16) or float."""
    a = [x for x in args]
    x = a[idx]
    x = (x.detach().float() if cast else x.detach()).clone().requires_grad_(True)
    if cast:
        rest = [to_float(v) for v in a]
        kwc = to_float(kw)
    else:
        rest, kwc = a, kw
    rest[idx] = x
    with torch.enable_grad():
        y = call(layer, tuple(rest), kwc)
        g = torch.autograd.grad((y.float() * dy.float()).sum(), x, allow_unused=True)[0]
    return None if g is None else g.float()


bad, untested, total = [], [], 0
for (i, n), (args, kw) in sorted(store.items()):
    dy = grads[(i, n)]
    layer = model.model.layers[i]
    for idx, name in enumerate(NAMES):
        if idx >= len(args) or not torch.is_tensor(args[idx]) or not args[idx].is_floating_point() or args[idx].numel() == 0:
            continue
        gb = vjp(layer, list(args), kw, idx, dy, False)
        orig = [(p, p.dtype) for p in layer.parameters()]
        for p, _ in orig:
            p.data = p.data.float()
        gf = vjp(layer, list(args), kw, idx, dy, True)
        for p, dt in orig:
            p.data = p.data.to(dt)
        if gf is None or float(gf.norm()) == 0.0:
            untested.append((i, n, name)); print("layer %2d visit %d input %-13s gradient exactly zero, NOT TESTED" % (i, n, name)); continue
        total += 1
        rel = float((gb - gf).norm() / gf.norm())
        cos = float(F.cosine_similarity(gb.reshape(-1), gf.reshape(-1), 0))
        ok = rel <= TOL_REL and cos >= TOL_COS
        if not ok:
            bad.append((i, n, name))
        print("layer %2d visit %d (%s) input %-13s: rel %.4f cosine %.5f |g| %.3e %s" % (i, n, type(layer).__name__, name, rel, cos, float(gf.norm()), "PASS" if ok else "FAIL"), flush=True)
print("LAYERVJP2 %d inputs tested, %d not tested (zero gradient): %s -> %s" % (total, len(untested), untested, "PASS" if not bad else "FAIL %s" % bad))

# decomposition of layer 6 visit 1 (measurement only)
key = (6, 1)
if key in store:
    args, kw = store[key]
    layer = model.model.layers[6]
    dy = grads[key]
    ref_w = [(p, p.dtype) for p in layer.parameters()]
    for p, _ in ref_w:
        p.data = p.data.float()
    gf = vjp(layer, list(args), kw, 0, dy, True)
    for p, dt in ref_w:
        p.data = p.data.to(dt)
    orig_forward = L.PackedExperts.forward

    def fp32_experts(self, hidden_states, top_k_index, top_k_weights):
        return L.PackedExpertsFn.apply(hidden_states.float(), top_k_index, top_k_weights, self).to(hidden_states.dtype)
    L.PackedExperts.forward = fp32_experts
    try:
        gm = vjp(layer, list(args), kw, 0, dy, False)
    finally:
        L.PackedExperts.forward = orig_forward
    gb = vjp(layer, list(args), kw, 0, dy, False)
    print("DECOMP layer 6 visit 1 hidden input vs FP32 layer: baseline bf16 rel %.4f, with the experts computed in FP32 inside the bf16 layer rel %.4f" %
          (float((gb - gf).norm() / gf.norm()), float((gm - gf).norm() / gf.norm())))
    sys.exit(1 if bad else 0)
sys.exit(1 if bad else 0)

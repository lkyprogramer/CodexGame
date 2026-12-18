#!/usr/bin/env python3
"""T52 LPW02 diagnostic for gap4 FAIL at model.final_input arg0 (measurement only, the gate of gaps2_contract.json stays FAIL).
Same seed, same captured call as lpw02_gaps2.py tiny; the module is evaluated in FP32 and FP64 with an eps sweep, and against an
FP64 finite-difference-free check (torch.autograd.gradcheck in FP64). usage: lpw02_diag_final.py"""
import torch

import lpw02_gaps as G
import lpw_model as L

torch.use_deterministic_algorithms(True)
torch.set_num_threads(4)
torch.manual_seed(20261202)
config, ref, pk = G.build_tiny(G.CFG_BANK)
ref.eval()
ids = torch.randint(0, 250, (1, 24), generator=torch.Generator().manual_seed(9))
cap = []
h = ref.model.final_input.register_forward_pre_hook(lambda m, a, k: cap.append((tuple(x.detach().clone() if torch.is_tensor(x) else x for x in a), {q: (v.detach().clone() if torch.is_tensor(v) else v) for q, v in k.items()})), with_kwargs=True)
with torch.no_grad():
    L.forward_hidden(ref, ids)
h.remove()
mod = ref.model.final_input
args, kwargs = cap[0]
print("calls", len(cap), "shapes", [tuple(a.shape) if torch.is_tensor(a) else a for a in args], "norms", [float(a.norm()) if torch.is_tensor(a) else None for a in args])
for dt in (torch.float32, torch.float64):
    m = mod.double() if dt == torch.float64 else mod
    a = [x.to(dt) if torch.is_tensor(x) and x.is_floating_point() else x for x in args]
    x0 = a[0]
    gen = torch.Generator().manual_seed(7)
    with torch.no_grad():
        o = m(*a, **kwargs)
        o = o[0] if isinstance(o, tuple) else o
    cot = torch.randn(o.shape, generator=gen, dtype=torch.float64)
    x = x0.clone().requires_grad_(True)
    out = m(x, *a[1:], **kwargs)
    out = out[0] if isinstance(out, tuple) else out
    s = (out.double() * cot).sum()
    (g,) = torch.autograd.grad(s, x)
    v = torch.randn(x0.shape, generator=gen, dtype=x0.dtype) * (x0.abs().mean() + 1e-3)
    an = float((g.double() * v.double()).sum())
    def f(y):
        with torch.no_grad():
            r = m(y, *a[1:], **kwargs)
            r = r[0] if isinstance(r, tuple) else r
            return float((r.double() * cot).sum())
    for eps in (1e-1, 3e-2, 1e-2, 3e-3, 1e-3, 1e-4, 1e-5):
        print("%s eps %.0e: ratio %.6f" % (dt, eps, (f(x0 + eps * v) - f(x0 - eps * v)) / (2 * eps) / an))
    print("%s analytic %.4e, output max %.3e, x0 mean abs %.3e" % (dt, an, float(o.abs().max()), float(x0.abs().mean())))
m = mod.double()
a = [x.double() if torch.is_tensor(x) and x.is_floating_point() else x for x in args]
def fn(x):
    r = m(x, *a[1:], **kwargs)
    return (r[0] if isinstance(r, tuple) else r)
print("gradcheck FP64 arg0:", torch.autograd.gradcheck(fn, (a[0].clone().requires_grad_(True),), eps=1e-6, atol=1e-5, rtol=1e-3, raise_exception=False))

#!/usr/bin/env python3
"""T52 LPW02 diagnostic for the gap3 FAIL (measurement only; gate unchanged). The FAIL: LoRA gradient rel 1.0e-2 between chunked and
full cross-entropy while the losses agree to 1e-7. Isolates the head: gradient of the loss at the last hidden state (bf16 head),
then LoRA gradients with the whole model in FP32 (64 tokens). usage: lpw02_diag_ce.py MODEL IDS"""
import sys

import torch
import torch.nn.functional as F

import lpw02_gaps as G
import lpw_model as L

model, params = G.setup(sys.argv[1])
G.lora_init(params, 2)
ids = G.real_ids(sys.argv[2], 256)


def full_loss(h):
    return F.cross_entropy(model.logit_softcap(model.lm_head(h[0, :-1]).float()), ids[0, 1:])


with torch.no_grad():
    h0 = L.forward_hidden(model, ids)
for name, fn in (("chunk 64", lambda h: L.chunked_loss(model, h, ids, chunk=64)), ("full", full_loss)):
    h = h0.detach().clone().requires_grad_(True)
    loss = fn(h)
    (g,) = torch.autograd.grad(loss, h)
    if name == "chunk 64":
        gc, lc = g.float(), float(loss)
    else:
        print("hidden-state gradient (bf16 hidden, head checkpointed in chunks vs full): loss rel %.2e, gradient rel %.3e, identical %s" %
              (abs(lc - float(loss)) / float(loss), G.rel(gc, g.float()), torch.equal(gc, g.float())))
        with torch.no_grad():
            r = L.chunked_loss(model, h0, ids, chunk=64)
            print("repeat of the chunked loss equals itself:", float(r) == float(L.chunked_loss(model, h0, ids, chunk=64)))
        # rounding check: full head evaluated on the same rows in two halves
        with torch.no_grad():
            full_logits = model.lm_head(h0[0, :-1])
            part = torch.cat([model.lm_head(h0[0, :128]), model.lm_head(h0[0, 128:255])])
            print("lm_head logits whole vs split: bitwise equal %s, max abs diff %.3e" % (torch.equal(full_logits, part), float((full_logits.float() - part.float()).abs().max())))
model.float(); torch.cuda.empty_cache()
ids = ids[:, :64]


def lora_grad(fn):
    for p in params:
        p.grad = None
    loss = fn()
    loss.backward()
    return float(loss), torch.cat([p.grad.float().reshape(-1) for p in params]).cpu()


lc, gc = lora_grad(lambda: L.chunked_loss(model, L.forward_hidden(model, ids), ids, chunk=16))
lf, gf = lora_grad(lambda: full_loss(L.forward_hidden(model, ids)))
print("FP32 model, 64 tokens (chunk 16 vs full): loss rel %.2e, LoRA gradient rel %.3e" % (abs(lc - lf) / lf, G.rel(gc, gf)))

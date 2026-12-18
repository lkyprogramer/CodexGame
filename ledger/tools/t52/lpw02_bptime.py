#!/usr/bin/env python3
"""T52 LPW02 diagnostic: does the backward pass below the LoRA layers (0-5) cost step time? usage: lpw02_bptime.py MODEL IDS
HF's gradient checkpointing enables input gradients, so layers 0-5 get a backward pass although no parameter there trains.
A/B on one 1024-token real sequence, 3 repeats each, alternating (ABABAB): A = input gradients on (as in train), B = off."""
import json
import sys
import time

import torch

import lpw_model as L

PATH, IDS = sys.argv[1], sys.argv[2]
ids_all = json.load(open(IDS))
ids_all = ids_all if isinstance(ids_all[0], int) else [t for row in ids_all for t in row]
ids = torch.tensor(ids_all[:1024], device="cuda")[None]
torch.manual_seed(20261201)
model = L.load_text_model(PATH)
params = L.attach_lora(model)
model.train()
model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
emb = model.get_input_embeddings()
print("input-grad hooks before:", len(emb._forward_hooks))
opt = torch.optim.AdamW(params, lr=5e-5, betas=(0.9, 0.95), weight_decay=0.0)


def set_input_grads(on):
    if hasattr(model, "disable_input_require_grads") and not on:
        model.disable_input_require_grads()
    if on and not emb._forward_hooks:
        model.enable_input_require_grads()


def grads_now(on):
    set_input_grads(on)
    times, grads = [], None
    for step in range(5):
        torch.cuda.synchronize(); t0 = time.time()
        loss = L.chunked_loss(model, L.forward_hidden(model, ids), ids)
        loss.backward()
        torch.cuda.synchronize(); times.append(time.time() - t0)
        grads = torch.cat([p.grad.reshape(-1) for p in params]).float().cpu()
        opt.zero_grad(set_to_none=True)
    return sorted(times[1:])[len(times[1:]) // 2], loss.item(), grads


ref = None
for rep in range(3):
    for on in (True, False):
        m, loss, g = grads_now(on)
        if ref is None:
            ref = g
        rel = float((g - ref).norm() / ref.norm())
        print("rep %d input gradients %s: median backward+forward step %.2f s loss %.6f LoRA grad rel vs first %.6f" %
              (rep, "on" if on else "off", m, loss, rel), flush=True)

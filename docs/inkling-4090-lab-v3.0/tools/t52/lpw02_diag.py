#!/usr/bin/env python3
"""T52 LPW02 diagnostics (NOT part of the receipt). usage: lpw02_diag.py timing|fd MODEL IDS.json
  timing   A/B of the train step time: token source (real / random) x in-process nvidia-smi sampler (off / 0.2 s)
  fd       per-tensor directional derivatives (frozen routing, FP32) for every LoRA tensor; gates fixed below
Gates set on 2026-12-01 before the first run: fd ratio (eps 3e-3) within [0.95, 1.05] for tensors whose gradient norm is
>= 2% of the total; smaller ones are reported only.
"""
import json
import subprocess
import sys
import threading
import time

import torch
import torch.nn.functional as F

import lpw_model as L

MODE, PATH, IDS = sys.argv[1], sys.argv[2], sys.argv[3]
SEED = 20261201
FAIL = []


def real_ids(n):
    ids = json.load(open(IDS))
    ids = ids if isinstance(ids[0], int) else [t for row in ids for t in row]
    return torch.tensor(ids[:n], device="cuda")[None]


def timing():
    torch.manual_seed(SEED)
    model = L.load_text_model(PATH)
    params = L.attach_lora(model)
    model.train()
    model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
    opt = torch.optim.AdamW(params, lr=5e-5, betas=(0.9, 0.95), weight_decay=0.0)
    for LEN, source, sampler in ((256, "real", "off"), (256, "random", "off"), (256, "real", "in"), (256, "real", "off"),
                                 (1024, "real", "off"), (1024, "random", "off")):
        if source == "real":
            ids = real_ids(LEN)
        else:
            g = torch.Generator("cuda").manual_seed(SEED)
            ids = torch.randint(0, 200000, (1, LEN), device="cuda", generator=g)
        stop = threading.Event()
        peak = [0]

        def sample():
            while not stop.is_set():
                out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                                     capture_output=True, text=True).stdout.strip()
                peak[0] = max(peak[0], int(out.splitlines()[0]))
                time.sleep(0.2)
        th = None
        if sampler == "in":
            th = threading.Thread(target=sample, daemon=True); th.start()
        times = []
        for step in range(9):
            torch.cuda.synchronize(); t0 = time.time()
            loss = L.chunked_loss(model, L.forward_hidden(model, ids), ids)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(params, 1.0)
            opt.step(); opt.zero_grad(set_to_none=True)
            torch.cuda.synchronize(); times.append(time.time() - t0)
        if th:
            stop.set(); th.join()
        w = sorted(times[3:])
        print("TIMING len %d ids %s sampler %s: median %.2f s/step (n=%d, min %.2f max %.2f, first %.2f)" %
              (LEN, source, sampler, w[len(w) // 2], len(w), w[0], w[-1], times[0]), flush=True)


def fd():
    torch.manual_seed(SEED)
    ids = real_ids(64)
    model = L.load_text_model(PATH)
    params = L.attach_lora(model)
    names = [n for n, p in model.named_parameters() if p.requires_grad]
    for p in params:
        with torch.no_grad():
            if p.shape[0] != 8:
                p.normal_(0, 1e-3)
    model.train()
    model.float()
    Router = type(model.model.layers[0].mlp.gate)
    original = Router.forward
    state = {"mode": "record", "store": {}, "iters": {}}

    def routed(self, hidden_states):
        logits, w, idx = original(self, hidden_states)
        key = id(self)
        if state["mode"] == "record":
            state["store"].setdefault(key, []).append(idx.detach().clone())
            return logits, w, idx
        idx = next(state["iters"][key])
        scores = self.score_fn(logits)
        wn = scores.gather(1, idx)
        wn = wn / (wn.sum(dim=-1, keepdim=True) + 1e-20)
        return logits, wn * self.routed_scaling_factor, idx
    Router.forward = routed

    def loss_only():
        state["iters"] = {k: iter(v) for k, v in state["store"].items()}
        with torch.no_grad():
            return L.chunked_loss(model, L.forward_hidden(model, ids), ids).item()
    for p in params:
        p.grad = None
    loss = L.chunked_loss(model, L.forward_hidden(model, ids), ids)
    loss.backward()
    grads = [p.grad.detach().clone() for p in params]
    state["mode"] = "replay"
    tot = float(torch.sqrt(sum((g * g).sum() for g in grads)))
    print("fp32 loss %.6f, gradient norm %.5f, replay loss %.6f (must equal the recorded one)" % (loss.item(), tot, loss_only()))
    eps = 3e-3
    worst = []
    for n, p, g in zip(names, params, grads):
        norm = float(g.norm())
        if norm < 1e-12:
            print("tensor", n, "zero gradient"); continue
        v = g / norm
        with torch.no_grad():
            p.add_(v, alpha=eps)
        hi = loss_only()
        with torch.no_grad():
            p.sub_(v, alpha=2 * eps)
        lo = loss_only()
        with torch.no_grad():
            p.add_(v, alpha=eps)
        ratio = (hi - lo) / (2 * eps) / norm
        big = norm >= 0.02 * tot
        ok = 0.95 <= ratio <= 1.05
        if big and not ok:
            FAIL.append(n)
        worst.append((abs(ratio - 1) if big else 0, n))
        print("tensor %-60s |g| %.5f (%.1f%%) ratio %.5f %s" %
              (n, norm, 100 * norm / tot, ratio, "gate" if big else "info"), flush=True)
    print("FD PER-TENSOR", "PASS" if not FAIL else "FAIL %s" % FAIL, "worst gated |ratio-1| %.4f" % max(worst)[0])
    sys.exit(1 if FAIL else 0)


{"timing": timing, "fd": fd}[MODE]()

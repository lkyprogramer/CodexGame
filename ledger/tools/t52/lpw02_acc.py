#!/usr/bin/env python3
"""T52 LPW02 gaps 8 and 9 on the real A4. usage: lpw02_acc.py acc MODEL IDS | causal MODEL IDS   (GPU; exit 1 on FAIL)
acc    (LPW 9.2): 1,024 real tokens, microbatch 1, accumulation 8 (8 fixed windows), AdamW lr 5e-5 (0.9, 0.95), clip 1.0,
       gradient checkpointing, 25 optimizer steps (5 warmup + 20 timed). Gates (gaps_contract.json, committed first):
       every step finite; base bytes sha256 unchanged; device headroom >= 2048 MiB; host RSS <= 48 GiB; mean micro-loss
       of the last 5 steps below the first 5; save / reload of the LoRA reproduces the hold-out loss exactly.
causal (LPW 8.4): 1,024 real tokens, positions 256, 512, 1020: gradient of hidden[:, :i] to inputs_embeds[:, i:] is exactly 0."""
import hashlib
import json
import os
import resource
import subprocess
import sys
import threading
import time

import torch

import lpw_model as L

MODE, PATH, IDS = sys.argv[1], sys.argv[2], sys.argv[3]
ids_all = json.load(open(IDS))
ids_all = ids_all if isinstance(ids_all[0], int) else [t for row in ids_all for t in row]
LEN, ACC, STEPS, LR = 1024, 8, 25, 5e-5
FAILS = []


def full_hash(model):
    h = hashlib.sha256()
    for n, p in sorted(list(model.named_parameters()) + list(model.named_buffers())):
        if not p.requires_grad:
            h.update(n.encode()); h.update(p.detach().contiguous().cpu().reshape(-1).view(torch.uint8).numpy().tobytes())
    for i, layer in enumerate(model.model.layers):
        for proj in ("w13", "w2"):
            w = getattr(layer.mlp.experts, proj)
            for t in (w.codes, w.scales) + ((w.factor,) if w.factor is not None else ()):
                h.update(("%d%s" % (i, proj)).encode())
                h.update(t.detach().contiguous().cpu().reshape(-1).view(torch.uint8).numpy().tobytes())
    return h.hexdigest()


def causal():
    torch.manual_seed(20261201)
    model = L.load_text_model(PATH)
    params = L.attach_lora(model)
    for p in params:
        with torch.no_grad():
            if p.shape[0] != 8:
                p.normal_(0, 1e-3)
    model.train()
    model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
    ids = torch.tensor(ids_all[:LEN], device="cuda")[None]
    for i in (256, 512, 1020):
        emb = model.model.embed_tokens(ids).detach().requires_grad_(True)
        h = model.model(inputs_embeds=emb, use_cache=False).last_hidden_state
        g = torch.Generator("cuda").manual_seed(i)
        (h[0, :i].float() * torch.randn(i, h.shape[-1], device="cuda", generator=g)).sum().backward()
        leak, used = float(emb.grad[0, i:].float().abs().max()), float(emb.grad[0, :i].float().abs().max())
        ok = leak == 0.0 and used > 0.0
        print("CAUSALITY 1024 tokens, i=%d: later-position grad max %g, earlier %g %s" % (i, leak, used, "PASS" if ok else "FAIL"), flush=True)
        if not ok:
            FAILS.append("causal %d" % i)
    print("RESULT", "FAIL %s" % FAILS if FAILS else "PASS")
    sys.exit(1 if FAILS else 0)


def acc():
    torch.manual_seed(20261201)
    model = L.load_text_model(PATH)
    params = L.attach_lora(model)
    model.train()
    model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
    opt = torch.optim.AdamW(params, lr=LR, betas=(0.9, 0.95), weight_decay=0.0)
    ids = torch.tensor(ids_all[:LEN * (ACC + 1)], device="cuda")[None]
    seqs = [ids[:, i * LEN:(i + 1) * LEN] for i in range(ACC)]
    hold = ids[:, ACC * LEN:(ACC + 1) * LEN]
    before = full_hash(model)
    print("base sha256 before", before, flush=True)
    peak = [0]
    stop = threading.Event()

    def sample():
        while not stop.is_set():
            out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                                 capture_output=True, text=True).stdout.strip()
            peak[0] = max(peak[0], int(out.splitlines()[0]))
            time.sleep(0.5)
    th = threading.Thread(target=sample, daemon=True); th.start()
    with torch.no_grad():
        ev0 = L.chunked_loss(model, L.forward_hidden(model, hold), hold).item()
    times, losses, ok = [], [], True
    for step in range(STEPS):
        torch.cuda.synchronize(); t0 = time.time()
        total = 0.0
        for s in seqs:
            loss = L.chunked_loss(model, L.forward_hidden(model, s), s) / ACC
            loss.backward(); total += loss.item()
        gn = torch.nn.utils.clip_grad_norm_(params, 1.0)
        fin = bool(torch.isfinite(gn)) and bool(torch.isfinite(torch.tensor(total)))
        if not fin:
            FAILS.append("non-finite step %d" % step)
        opt.step(); opt.zero_grad(set_to_none=True)
        torch.cuda.synchronize()
        times.append(time.time() - t0); losses.append(total)
        print("step %2d loss %.5f gradnorm %.4f finite %s seconds %.2f" % (step, total, float(gn), fin, times[-1]), flush=True)
    warm = sorted(times[5:])
    print("ACC len %d acc %d lr %g: 20 timed optimizer steps median %.2f s (= %.3f s/microbatch), min %.2f max %.2f, total %.1f s" %
          (LEN, ACC, LR, warm[len(warm) // 2], warm[len(warm) // 2] / ACC, warm[0], warm[-1], sum(times)))
    first5, last5 = sum(losses[:5]) / 5, sum(losses[-5:]) / 5
    print("loss mean first 5 steps %.5f, last 5 %.5f (decrease %s)" % (first5, last5, last5 < first5))
    if not last5 < first5:
        FAILS.append("loss did not decrease")
    with torch.no_grad():
        ev = L.chunked_loss(model, L.forward_hidden(model, hold), hold).item()
    sd = {n: p.detach().cpu().clone() for n, p in model.named_parameters() if p.requires_grad}
    import tempfile
    tmp = tempfile.mkdtemp()
    torch.save(sd, tmp + "/lora.pt")
    with torch.no_grad():
        for p in params:
            p.zero_()
        changed = L.chunked_loss(model, L.forward_hidden(model, hold), hold).item()
        got = torch.load(tmp + "/lora.pt", weights_only=True)
        for n, p in model.named_parameters():
            if p.requires_grad:
                p.copy_(got[n].to(p.device))
        ev2 = L.chunked_loss(model, L.forward_hidden(model, hold), hold).item()
    os.remove(tmp + "/lora.pt"); os.rmdir(tmp)
    stop.set(); th.join()
    after = full_hash(model)
    print("hold-out loss before %.5f after %.5f, zeroed %.5f, reloaded %.5f (reload exact %s)" % (ev0, ev, changed, ev2, ev2 == ev))
    print("base sha256 after ", after, "identical", before == after)
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024
    total_mib = int(subprocess.run(["nvidia-smi", "--query-gpu=memory.total", "--format=csv,noheader,nounits"],
                                   capture_output=True, text=True).stdout.split()[0])
    print("peak device %d MiB of %d (headroom %d), torch max reserved %.3f GiB, host RSS %d MiB" %
          (peak[0], total_mib, total_mib - peak[0], torch.cuda.max_memory_reserved() / 2**30, rss))
    if before != after:
        FAILS.append("base bytes")
    if total_mib - peak[0] < 2048 or rss > 49152:
        FAILS.append("memory")
    if ev2 != ev:
        FAILS.append("reload")
    print("ACC", "PASS" if not FAILS else "FAIL %s" % FAILS)
    sys.exit(1 if FAILS else 0)


{"acc": acc, "causal": causal}[MODE]()

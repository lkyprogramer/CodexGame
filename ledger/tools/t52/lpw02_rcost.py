#!/usr/bin/env python3
"""T52 LPW02 R1 / R2 / R3 training-step cost (real text, LPW_CHUNK from env). usage: lpw02_rcost.py MODEL IDS.json PASSES   (one process per pass count: two models do not fit)
Not a gate: reports median step time and peak memory per core pass count at 256 and 1024 tokens, 1 microbatch."""
import json
import subprocess
import sys
import threading
import time

import torch

import lpw_model as L

PATH, IDS, PASSES = sys.argv[1], sys.argv[2], int(sys.argv[3])
ids_all = json.load(open(IDS))
ids_all = ids_all if isinstance(ids_all[0], int) else [t for row in ids_all for t in row]
for passes in (PASSES,):
    torch.manual_seed(20261201)
    torch.cuda.empty_cache()
    torch.cuda.reset_peak_memory_stats()
    model = L.load_text_model(PATH, passes=passes)
    params = L.attach_lora(model)
    model.train()
    model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
    opt = torch.optim.AdamW(params, lr=5e-5, betas=(0.9, 0.95), weight_decay=0.0)
    for LEN in (256, 1024):
        ids = torch.tensor(ids_all[:LEN], device="cuda")[None]
        peak = [0]
        stop = threading.Event()

        def sample():
            while not stop.is_set():
                out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                                     capture_output=True, text=True).stdout.strip()
                peak[0] = max(peak[0], int(out.splitlines()[0]))
                time.sleep(0.2)
        th = threading.Thread(target=sample, daemon=True); th.start()
        times = []
        for step in range(8):
            torch.cuda.synchronize(); t0 = time.time()
            loss = L.chunked_loss(model, L.forward_hidden(model, ids), ids)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(params, 1.0)
            opt.step(); opt.zero_grad(set_to_none=True)
            torch.cuda.synchronize(); times.append(time.time() - t0)
        stop.set(); th.join()
        w = sorted(times[2:])
        print("RCOST passes %d len %d: median %.2f s/step (n=%d, min %.2f max %.2f, first %.2f) smi peak %d MiB reserved %.2f GiB" %
              (passes, LEN, w[len(w) // 2], len(w), w[0], w[-1], times[0], peak[0], torch.cuda.max_memory_reserved() / 2**30), flush=True)
    del model, params, opt
    import gc; gc.collect(); torch.cuda.empty_cache()

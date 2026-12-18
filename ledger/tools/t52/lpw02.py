#!/usr/bin/env python3
"""T52 LPW02 checks on the real A4 weights. usage: lpw02.py MODE MODEL_DIR [options]   (GPU, idle; exit 1 on FAIL)
  dequant              packed decode (dense_many on the GPU) vs transformers' dequantizer: every expert of every layer
  module LAYER         packed experts vs a dense bf16 module: output, input grad, routing-weight grad
  realvjp IDS [LEN]    expert input VJP vs an FP32 dense reference on real inputs and real upstream gradients
  grad IDS [LEN]       LoRA gradients: bf16 batched and per-expert paths vs an FP32 reference with frozen routing,
                       checkpointing on/off, causality by gradient, base loss without and with a zero LoRA
  train IDS LEN STEPS [ACC] [--hash]   real-text optimizer steps: time, loss, peak memory, save/reload, base bytes
  probe LEN STEPS      legacy random-id timing probe (kept for the v3.0.60 receipt)
Tolerances are frozen in contract.json BEFORE the runs that use them (LPW contract section 8.3).
"""
import json
import sys
import time

import torch
import torch.nn.functional as F

import lpw_model as L
from transformers import AutoConfig
from transformers.core_model_loading import Inkling2LoopDequantizeExperts

MODE, PATH = sys.argv[1], sys.argv[2]
ARGS = sys.argv[3:]
T = L.Tables("cpu")
FAILS = []
TOL = json.load(open(__import__("os").path.join(__import__("os").path.dirname(__import__("os").path.abspath(__file__)), "contract.json")))["tolerances"]


def raw_stacks(layer, proj):
    from safetensors import safe_open
    from pathlib import Path
    f = sorted(Path(PATH).glob("model-*.safetensors"))[0]
    key = "model.llm.layers.%d.mlp.experts.%s_" % (layer, proj)
    with safe_open(f, framework="pt", device="cpu") as st:
        return {k[len(key):]: st.get_tensor(k) for k in st.keys() if k.startswith(key)}


def layer_formats():
    from safetensors import safe_open
    from pathlib import Path
    f = sorted(Path(PATH).glob("model-*.safetensors"))[0]
    with safe_open(f, framework="pt", device="cpu") as st:
        ks = set(st.keys())
    return {i: "nvfp4" if "model.llm.layers.%d.mlp.experts.w13_weight_amax" % i in ks else "mxfp8"
            for i in range(64) if "model.llm.layers.%d.mlp.experts.w13_weight" % i in ks}


def check_dequant():
    """Every expert of every layer: L.ExpertWeights.dense_many on the GPU against transformers' dequantizer (also on the
    GPU), bf16, bit for bit; plus the per-expert `dense` for the first and last expert."""
    fmts = layer_formats()
    print("formats", fmts)
    t = L.Tables("cuda")
    bad = total = 0
    worst = 0
    for layer, fmt in fmts.items():
        for proj in ("w13", "w2"):
            parts = raw_stacks(layer, proj)
            mine = L.ExpertWeights(parts, "cuda", t)
            E, N, K = mine.shape
            parts = {k: v.cuda() for k, v in parts.items()}
            for a in range(0, E, 8):
                es = list(range(a, min(a + 8, E)))
                got = mine.dense_many(es, torch.bfloat16)
                for j, e in enumerate(es):
                    sub = {"p0": parts["weight"][e:e + 1], "p1": parts["weight_scale"][e:e + 1]}
                    if mine.nvfp4:
                        sub["p2"], sub["p3"] = parts["weight_amax"][e:e + 1], parts["weight_outer_scale_denominator"]
                    op = Inkling2LoopDequantizeExperts()
                    ref = op.convert(sub, ["p0", "p1", "p2", "p3"], ["o"], model=None, full_layer_name="x")["o"][0].to(torch.bfloat16)
                    same = torch.equal(ref, got[j]) and (e not in (0, E - 1) or torch.equal(ref, mine.dense(e, torch.bfloat16)))
                    bad += not same
                    total += 1
                    if not same:
                        worst += 1
                        if worst < 4:
                            print("layer", layer, proj, fmt, "expert", e, "MISMATCH")
            del parts, mine, got
        torch.cuda.empty_cache()
        print("layer", layer, fmt, "done, mismatches so far", bad, flush=True)
    print("DEQUANT", "PASS" if not bad else "FAIL", "%d of %d matrices identical" % (total - bad, total))
    if bad:
        FAILS.append("dequant")


def check_module():
    layer = int(ARGS[0])
    cfg = AutoConfig.from_pretrained(PATH).get_text_config()
    torch.manual_seed(0)
    parts13, parts2 = raw_stacks(layer, "w13"), raw_stacks(layer, "w2")
    t = L.Tables("cuda")
    mod = L.PackedExperts(cfg).cuda()
    mod.w13, mod.w2 = L.ExpertWeights(parts13, "cuda", t), L.ExpertWeights(parts2, "cuda", t)
    # dense reference: the same decode, then plain parameters
    E = mod.num_experts
    w13 = torch.stack([mod.w13.dense(e, torch.bfloat16) for e in range(E)])
    w2 = torch.stack([mod.w2.dense(e, torch.bfloat16) for e in range(E)])
    N, D, k = 512, w13.shape[2], cfg.num_experts_per_tok
    x0 = (torch.randn(N, D, device="cuda") * 0.5).to(torch.bfloat16)
    idx = torch.stack([torch.randperm(E, device="cuda")[:k] for _ in range(N)])
    w0 = torch.softmax(torch.randn(N, k, device="cuda"), -1)

    def dense_forward(x, w):
        out = torch.zeros(N, D, device="cuda", dtype=torch.float32)
        for e in range(E):
            pos = (idx == e).nonzero()
            if not len(pos):
                continue
            t_, s_ = pos[:, 0], pos[:, 1]
            y = F.linear(x[t_], w13[e])
            h = mod.act_fn(y[..., 0::2], y[..., 1::2])
            o = F.linear(h, w2[e])
            out = out.index_add(0, t_, (o.float() * w[t_, s_, None].float()))
        return out.to(torch.bfloat16)
    res = {}

    def loop(x, w):
        class Loop(torch.autograd.Function):
            @staticmethod
            def forward(ctx, x, w):
                ctx.save_for_backward(x, w)
                return mod.run_loop(x, idx, w)

            @staticmethod
            def backward(ctx, dy):
                x, w = ctx.saved_tensors
                return mod.vjp_loop(x, idx, w, dy)
        return Loop.apply(x, w)
    for name, fn in (("packed", lambda x, w: mod(x, idx, w)), ("loop", loop), ("dense", dense_forward)):
        x, w = x0.clone().requires_grad_(True), w0.clone().requires_grad_(True)
        y = fn(x, w)
        g = torch.randn(N, D, device="cuda", generator=torch.Generator("cuda").manual_seed(1))
        (y.float() * g).sum().backward()
        res[name] = (y.detach().float(), x.grad.float(), w.grad.float())
    rel = [float((a - b).norm() / b.norm()) for a, b in zip(res["packed"], res["dense"])]
    print("module layer", layer, "nvfp4", mod.w13.nvfp4, "packed-vs-dense rel diff out/dx/dw", rel,
          "packed-vs-loop", [float((a - b).norm() / b.norm()) for a, b in zip(res["packed"], res["loop"])])
    ok = max(rel) < TOL["module_bf16_rel"]
    print("MODULE", "PASS" if ok else "FAIL", "(bf16 reference, tolerance", TOL["module_bf16_rel"], ")")
    if not ok:
        FAILS.append("module")


def full_hash(model):
    """SHA-256 over every frozen tensor: parameters, buffers and the packed expert bytes."""
    import hashlib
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


def check_realvjp():
    """Per-layer input VJP of the packed experts against an FP32 dense reference, on REAL inputs and REAL upstream
    gradients captured from a forward/backward of real text (first visit of every layer, visits 2 and 3 of core ones)."""
    LEN = int(ARGS[1]) if len(ARGS) > 1 else 64
    torch.manual_seed(20261201)
    model = L.load_text_model(PATH)
    params = L.attach_lora(model)
    for p in params:
        if p.shape[0] != 8:
            p.data.normal_(0, 1e-3)
    ids = real_ids(LEN)
    captured = []
    calls = {}
    orig_run, orig_vjp = L.PackedExperts.run, L.PackedExperts.vjp

    def run(self, x, idx, w):
        calls[id(self)] = calls.get(id(self), 0) + 1
        return orig_run(self, x, idx, w)

    def vjp(self, x, idx, w, dy):
        captured.append((self, x.detach().clone(), idx.detach().clone(), w.detach().clone(), dy.detach().clone()))
        return orig_vjp(self, x, idx, w, dy)
    L.PackedExperts.run, L.PackedExperts.vjp = run, vjp
    model.train()
    model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
    loss = L.chunked_loss(model, L.forward_hidden(model, ids), ids)
    loss.backward()
    L.PackedExperts.run, L.PackedExperts.vjp = orig_run, orig_vjp
    names = {id(layer.mlp.experts): i for i, layer in enumerate(model.model.layers)}
    worst = 0.0
    visits = {}
    for mod, x, idx, w, dy in captured:
        i = names[id(mod)]
        visits[i] = visits.get(i, 0) + 1
        # fp32 reference: per-expert dense decode in fp32
        E = mod.num_experts
        dx_ref = torch.zeros_like(x, dtype=torch.float32)
        dw_ref = torch.zeros_like(w)
        for e, t, s in mod.segments(idx):
            W1, W2 = mod.w13.dense(e, torch.float32), mod.w2.dense(e, torch.float32)
            xe = x[t].float().requires_grad_(True)
            with torch.enable_grad():
                y = F.linear(xe, W1)
                h = mod.act_fn(y[..., 0::2], y[..., 1::2])
                o = F.linear(h, W2)
                c = o * w[t, s, None].float()
                (g,) = torch.autograd.grad(c, xe, dy[t].float())
            dx_ref.index_add_(0, t, g)
            dw_ref[t, s] = (dy[t].float() * o.detach()).sum(-1)
        dx, dw = mod.vjp(x, idx, w, dy)
        r = [float((dx.float() - dx_ref).norm() / dx_ref.norm()), float((dw - dw_ref).norm() / dw_ref.norm())]
        worst = max(worst, *r)
        print("layer %2d visit %d packed VJP vs FP32 dense: dx rel %.4f dw rel %.4f (%s)" %
              (i, visits[i], r[0], r[1], "nvfp4" if mod.w13.nvfp4 else "mxfp8"), flush=True)
    ok = worst <= TOL["realvjp_rel"]
    print("REALVJP worst rel diff %.4f (tolerance %g)" % (worst, TOL["realvjp_rel"]), "PASS" if ok else "FAIL")
    if not ok:
        FAILS.append("realvjp")


def check_train():
    """Real-text training probe: STEPS optimizer steps of ACC microbatches of one sequence window each (5 warmup +
    20 timed steps in the contract). Reports loss on the first window, grad norms, peak device and host memory,
    a full sha256 of all frozen bytes before / after, and save / reload on the same parameters."""
    import os
    import resource
    import subprocess
    import threading
    LEN, STEPS = int(ARGS[1]), int(ARGS[2])
    ACC = int(ARGS[3]) if len(ARGS) > 3 else 1
    HASH = "--hash" in ARGS
    torch.manual_seed(20261201)
    ids = real_ids(LEN * (ACC + 1))
    model = L.load_text_model(PATH)
    params = L.attach_lora(model)
    model.train()
    model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
    before = full_hash(model) if HASH else None
    opt = torch.optim.AdamW(params, lr=1e-3, betas=(0.9, 0.95), weight_decay=0.0)
    peak = [0]
    stop = threading.Event()

    def sample():
        while not stop.is_set():
            out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                                 capture_output=True, text=True).stdout.strip()
            peak[0] = max(peak[0], int(out.splitlines()[0]))
            time.sleep(0.2)
    th = threading.Thread(target=sample, daemon=True); th.start()
    if ids.shape[1] < LEN * (ACC + 1):
        raise SystemExit("not enough real tokens")
    seqs = [ids[:, i * LEN:(i + 1) * LEN] for i in range(ACC)]
    hold = ids[:, ACC * LEN:(ACC + 1) * LEN]
    times, first_loss = [], None
    for step in range(STEPS):
        torch.cuda.synchronize(); t0 = time.time()
        total = 0.0
        for s in seqs:
            loss = L.chunked_loss(model, L.forward_hidden(model, s), s) / ACC
            loss.backward(); total += loss.item()
        gn = torch.nn.utils.clip_grad_norm_(params, 1.0)
        finite = bool(torch.isfinite(gn))
        opt.step(); opt.zero_grad(set_to_none=True)
        torch.cuda.synchronize(); dt = time.time() - t0
        first_loss = total if first_loss is None else first_loss
        times.append(dt)
        if step < 3 or step % 5 == 4 or not finite:
            print("step %d loss %.5f gradnorm %.4f finite %s seconds %.2f" % (step, total, float(gn), finite, dt), flush=True)
    warm = times[5:] if len(times) > 5 else times
    print("TIMING len %d acc %d: %d timed steps, median %.2f s/step (= %.2f s/microbatch), min %.2f max %.2f" %
          (LEN, ACC, len(warm), sorted(warm)[len(warm) // 2], sorted(warm)[len(warm) // 2] / ACC, min(warm), max(warm)))
    # evaluation switch, then save / reload on the same parameter state
    model.eval()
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
    ok = total < first_loss and ev2 == ev and changed != ev
    print("TRAIN loss first %.5f last %.5f (decrease %s) | eval %.5f, LoRA zeroed %.5f, reloaded %.5f (reload exact %s)" %
          (first_loss, total, total < first_loss, ev, changed, ev2, ev2 == ev), "PASS" if ok else "FAIL")
    if not ok:
        FAILS.append("train")
    after = full_hash(model) if HASH else None
    if HASH:
        print("BASE BYTES sha256 %s -> %s identical %s" % (before, after, before == after))
        if before != after:
            FAILS.append("base bytes")
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024
    total_mib = int(subprocess.run(["nvidia-smi", "--query-gpu=memory.total", "--format=csv,noheader,nounits"],
                                   capture_output=True, text=True).stdout.split()[0])
    head = total_mib - peak[0]
    print("MEMORY peak device (nvidia-smi 0.2 s samples) %d MiB, headroom %d MiB of %d, torch max reserved %.3f GiB, host RSS %d MiB" %
          (peak[0], head, total_mib, torch.cuda.max_memory_reserved() / 2**30, rss))
    if head < TOL["headroom_mib"] or rss > TOL["rss_mib"]:
        FAILS.append("memory")


def check_probe():
    LEN, STEPS = int(ARGS[0]), int(ARGS[1])
    torch.cuda.reset_peak_memory_stats()
    t0 = time.time()
    model = L.load_text_model(PATH)
    print("load_s", round(time.time() - t0, 1), "alloc_GiB", round(torch.cuda.memory_allocated() / 2**30, 3))
    params = L.attach_lora(model)
    n = sum(p.numel() for p in params)
    print("lora_params", n, "expected 1032192", n == 1032192)
    model.train()  # HF checkpointing needs train mode; dropout is 0 and weights frozen
    model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
    opt = torch.optim.AdamW(params, lr=5e-5, betas=(0.9, 0.95), weight_decay=0.0)
    torch.manual_seed(0)
    ids = torch.randint(0, 200000, (1, LEN), device="cuda")
    times = []
    for step in range(STEPS):
        torch.cuda.synchronize(); t0 = time.time()
        hidden = L.forward_hidden(model, ids)
        loss = L.chunked_loss(model, hidden, ids)
        loss.backward()
        torch.cuda.synchronize(); t1 = time.time()
        gn = torch.nn.utils.clip_grad_norm_(params, 1.0)
        opt.step(); opt.zero_grad(set_to_none=True)
        torch.cuda.synchronize(); t2 = time.time()
        times.append((t1 - t0, t2 - t1))
        print("step", step, "loss %.5f" % loss.item(), "gradnorm %.4g" % float(gn), "fwd+bwd_s %.2f" % (t1 - t0),
              "opt_s %.3f" % (t2 - t1), "peak_alloc_GiB %.3f" % (torch.cuda.max_memory_allocated() / 2**30),
              "peak_reserved_GiB %.3f" % (torch.cuda.max_memory_reserved() / 2**30), flush=True)
    med = sorted(t[0] for t in times[1:] or times)[(len(times[1:] or times)) // 2]
    print("PROBE len", LEN, "median_step_s %.2f" % med, "peak_reserved_GiB %.3f" %
          (torch.cuda.max_memory_reserved() / 2**30))


def real_ids(n):
    ids = json.load(open(ARGS[0]))
    ids = ids if isinstance(ids[0], int) else [t for row in ids for t in row]
    return torch.tensor(ids[:n], device="cuda")[None]




def check_grad():
    """LoRA gradients on real weights and real text. An FP32 whole-model reference (the same code with model.float())
    is compared with the bf16 batched path and the bf16 per-expert path; all use the routing recorded in the first run.
    Gates are in contract.json (frozen before the first GPU run)."""
    import statistics
    LEN = int(ARGS[1]) if len(ARGS) > 1 else 64
    SEED = 20261201
    torch.manual_seed(SEED)
    ids = real_ids(LEN)
    model = L.load_text_model(PATH)
    model.train()
    ckpt_off = {"use_reentrant": False}

    def loss_only(fn=lambda: L.chunked_loss(model, L.forward_hidden(model, ids), ids)):
        with torch.no_grad():
            return fn().item()
    base_loss = loss_only()
    params = L.attach_lora(model)
    ok_zero = loss_only() == base_loss  # zero LoRA reproduces the base model exactly
    for p in params:
        with torch.no_grad():
            if p.shape[0] != 8:
                p.normal_(0, 1e-3)
    print("base loss %.6f, with zero LoRA identical %s, LoRA parameters %d" %
          (base_loss, ok_zero, sum(p.numel() for p in params)), "PASS" if ok_zero and sum(p.numel() for p in params) == 1032192 else "FAIL")
    if not ok_zero or sum(p.numel() for p in params) != 1032192:
        FAILS.append("zero lora / count")
    Router = type(model.model.layers[0].mlp.gate)
    original = Router.forward
    state = {"mode": "record", "store": {}, "iters": {}}

    def routed(self, hidden_states):
        logits, w, idx = original(self, hidden_states)
        key = id(self)
        if state["mode"] == "record":
            state["store"].setdefault(key, []).append(idx.detach().clone())
            return logits, w, idx
        if state["mode"] == "free":
            return logits, w, idx
        idx = next(state["iters"][key])
        scores = self.score_fn(logits)
        wn = scores.gather(1, idx)
        wn = wn / (wn.sum(dim=-1, keepdim=True) + 1e-20)
        return logits, wn * self.routed_scaling_factor, idx
    Router.forward = routed

    def grads(reset=True, loop=False):
        if reset:
            state["iters"] = {k: iter(v) for k, v in state["store"].items()}
        if loop:
            save = L.PackedExperts.run, L.PackedExperts.vjp
            L.PackedExperts.run, L.PackedExperts.vjp = L.PackedExperts.run_loop, L.PackedExperts.vjp_loop
        for p in params:
            p.grad = None
        loss = L.chunked_loss(model, L.forward_hidden(model, ids), ids)
        loss.backward()
        if loop:
            L.PackedExperts.run, L.PackedExperts.vjp = save
        return float(loss), [p.grad.detach().float().clone() for p in params]

    def compare(name, a, b):
        va, vb = torch.cat([x.reshape(-1) for x in a]), torch.cat([x.reshape(-1) for x in b])
        rel = float((va - vb).norm() / vb.norm())
        cos = float(F.cosine_similarity(va, vb, 0))
        per = [float((x - y).norm() / (y.norm() + 1e-30)) for x, y in zip(a, b)]
        print("%s whole-vector rel %.4f cosine %.4f | per-tensor rel median %.4f max %.4f" %
              (name, rel, cos, statistics.median(per), max(per)), flush=True)
        return rel, cos, max(per)
    state["mode"] = "record"
    loss_b, gB = grads()               # bf16 batched, records routes
    state["mode"] = "replay"
    loss_r, gR = grads()               # the replay itself must change nothing
    ok = loss_r == loss_b and all(torch.equal(a, b) for a, b in zip(gR, gB))
    print("REPLAY reproduces the recorded run exactly:", "PASS" if ok else "FAIL")
    (None if ok else FAILS.append("replay"))
    loss_l, gL = grads(loop=True)      # bf16 per expert, same routes
    # checkpointing: free routing, on and off must agree
    state["mode"] = "free"
    model.gradient_checkpointing_enable(gradient_checkpointing_kwargs=ckpt_off)
    _, g_on = grads()
    model.gradient_checkpointing_disable()
    _, g_off = grads()
    r_ck = compare("checkpointing on vs off (bf16, free routing)", g_on, g_off)
    ok = r_ck[0] <= TOL["checkpoint_rel"]
    print("CHECKPOINT", "PASS" if ok else "FAIL"); (None if ok else FAILS.append("checkpoint"))
    # causality (gradient must be exactly zero where no information may flow)
    emb = model.model.embed_tokens(ids).detach().requires_grad_(True)
    for i in (LEN // 4, LEN * 3 // 4):
        if emb.grad is not None:
            emb.grad = None
        h = model.model(inputs_embeds=emb, use_cache=False).last_hidden_state
        (h[0, :i].float() * torch.randn(i, h.shape[-1], device=h.device)).sum().backward()
        leak, used = float(emb.grad[0, i:].float().abs().max()), float(emb.grad[0, :i].float().abs().max())
        ok = leak == 0.0 and used > 0.0
        print("CAUSALITY i=%d later-position grad max %g, earlier %g" % (i, leak, used), "PASS" if ok else "FAIL")
        (None if ok else FAILS.append("causality %d" % i))
    # FP32 reference with the same routes
    state["mode"] = "replay"
    for p in model.parameters():
        if p.grad is not None:
            p.grad = None
    model.float()
    loss_f, gF = grads()               # fp32 batched
    loss_fl, gFl = grads(loop=True)    # fp32 per expert
    print("losses bf16 batched %.5f, bf16 per-expert %.5f, fp32 batched %.6f, fp32 per-expert %.6f" % (loss_b, loss_l, loss_f, loss_fl))
    r_impl = compare("FP32 batched vs FP32 per-expert", gF, gFl)
    r_b = compare("bf16 batched vs FP32 reference", gB, gF)
    r_l = compare("bf16 per-expert vs FP32 reference (noise calibration)", gL, gF)
    ok = r_impl[0] <= TOL["fp32_impl_rel"]
    print("FP32 IMPLEMENTATIONS", "PASS" if ok else "FAIL"); (None if ok else FAILS.append("fp32 impl"))
    ok = r_b[0] <= TOL["bf16_rel_factor"] * r_l[0] + TOL["bf16_rel_slack"] and r_b[1] >= max(TOL["bf16_cos_min"], r_l[1] - 0.02)
    print("BF16 BATCHED", "PASS" if ok else "FAIL", "(limit rel %.4f)" % (TOL["bf16_rel_factor"] * r_l[0] + TOL["bf16_rel_slack"]))
    (None if ok else FAILS.append("bf16 batched"))
    # FP32 directional derivative with frozen routes
    tot = torch.sqrt(sum((g * g).sum() for g in gF)).item()
    d = [g / tot for g in gF]

    def loss_at(eps):
        state["iters"] = {k: iter(v) for k, v in state["store"].items()}
        with torch.no_grad():
            for p, v in zip(params, d):
                p.add_(v.to(p.dtype), alpha=eps)
            out = L.chunked_loss(model, L.forward_hidden(model, ids), ids).item()
            for p, v in zip(params, d):
                p.sub_(v.to(p.dtype), alpha=eps)
        return out
    fd = {}
    for eps in (1e-3, 3e-3, 1e-2):
        fd[eps] = (loss_at(eps) - loss_at(-eps)) / (2 * eps) / tot
        print("directional derivative fp32, frozen routing, eps %g: ratio %.5f" % (eps, fd[eps]), flush=True)
    ok = TOL["fd_lo"] <= fd[1e-3] <= TOL["fd_hi"]
    print("DIRECTIONAL DERIVATIVE eps 1e-3", "PASS" if ok else "FAIL")
    (None if ok else FAILS.append("fd"))
    Router.forward = original



MODES = {"dequant": check_dequant, "module": check_module, "realvjp": check_realvjp, "grad": check_grad, "train": check_train,
         "probe": check_probe}
MODES[MODE]()
if FAILS:
    print("RESULT FAIL", FAILS)
else:
    print("RESULT PASS")
sys.exit(1 if FAILS else 0)

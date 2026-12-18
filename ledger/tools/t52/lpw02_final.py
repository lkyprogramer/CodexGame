#!/usr/bin/env python3
"""T52 LPW02 closing runs (v3.0.69, gates in final_contract.json).
usage: lpw02_final.py regate | samples BINARY MODEL LPW01_RUN_DIR OUT.json | train MODEL SAMPLES PASSES OUT.pt | reload MODEL SAMPLES PASSES OUT.pt | acc MODEL IDS LEN PASSES"""
import hashlib
import json
import os
import re
import resource
import subprocess
import sys
import threading
import time

import torch
import torch.nn.functional as F

MODE = sys.argv[1]
if MODE in ("train", "reload", "acc"):
    import lpw_model as L
    from torch.utils.checkpoint import checkpoint

FAILS = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name, detail, flush=True)
    if not ok:
        FAILS.append(name)


# ---- regate ------------------------------------------------------------------------------------------------------

def regate():
    import lpw02_gaps as G
    import lpw_model as L
    torch.use_deterministic_algorithms(True); torch.set_num_threads(4)
    torch.manual_seed(20261206)
    config, ref, pk = G.build_tiny(G.CFG_BANK)
    ref.eval()
    ids = torch.randint(0, 250, (1, 24), generator=torch.Generator().manual_seed(11))
    cap = []
    mod = ref.model.final_input
    h = mod.register_forward_pre_hook(lambda m, a, k: cap.append((tuple(x.detach().clone() if torch.is_tensor(x) else x for x in a), dict(k))), with_kwargs=True)
    with torch.no_grad():
        L.forward_hidden(ref, ids)
    h.remove()
    for p in ref.parameters():
        p.requires_grad_(False)
    args, kwargs = cap[0]
    x0 = args[0]

    def f_out(y):
        r = mod(y, *args[1:], **kwargs)
        return (r[0] if isinstance(r, tuple) else r)
    with torch.no_grad():
        o = f_out(x0)
    gen = torch.Generator().manual_seed(77)
    cot = torch.randn(o.shape, generator=gen, dtype=torch.float64)

    def sc(y):
        return (f_out(y).double() * cot).sum()
    x = x0.clone().requires_grad_(True)
    (g,) = torch.autograd.grad(sc(x), x)
    xc = x0.clone().requires_grad_(True)
    (gc,) = torch.autograd.grad(sc(0.9 * xc.detach() + 0.1 * xc), xc)
    rows = []
    for d in range(8):
        v = torch.randn(x0.shape, generator=gen, dtype=x0.dtype) * (x0.abs().mean() + 1e-3)
        an, anc = float((g.double() * v.double()).sum()), float((gc.double() * v.double()).sum())
        with torch.no_grad():
            fd = {e: float((sc(x0 + e * v) - sc(x0 - e * v)) / (2 * e)) for e in (1e-3, 1e-4, 1e-5)}
        rows.append((an, anc, fd))
    med = sorted(abs(a) for a, _, _ in rows)[4]
    skipped = 0
    for i, (an, anc, fd) in enumerate(rows):
        if abs(an) < 0.1 * med:
            skipped += 1
            print("  direction %d: analytic %.3e (small, reported only)" % (i, an)); continue
        r = {e: fd[e] / an for e in fd}
        ok = 0.97 <= r[1e-4] <= 1.03
        check("gap4 final_input direction %d" % i, ok, "analytic %.4e ratio eps 1e-4 %.5f (1e-3 %.5f, 1e-5 %.5f)" % (an, r[1e-4], r[1e-3], r[1e-5]))
        check("gap4 final_input direction %d control rejected" % i, not (0.97 <= fd[1e-4] / anc <= 1.03))
    check("gap4 small-direction count", skipped <= 2, "%d" % skipped)


# ---- samples -----------------------------------------------------------------------------------------------------

def samples(binary, model, run, out):
    import urllib.request
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import lpw_data as D
    probs = {p["id"]: p for p in D.build()}
    arch = {r["id"]: r for r in map(json.loads, open(run + "/r3.jsonl"))}
    ok_ids = sorted((r["usage"]["total_tokens"], i) for i, r in arch.items() if r["finish"] == "stop" and r["usage"]["total_tokens"] <= 768)
    pick = [i for _, i in ok_ids[:32]]
    print("picked", len(pick), pick)
    env = dict(os.environ, ASTRAL_PASSES="3")
    p = subprocess.Popen([binary, "serve", model, "--no-draft", "--ctx", "8192", "--host", "127.0.0.1", "--port", "18323", "--name", "lpw01"],
                         env=env, stdout=open(out + ".server.log", "w"), stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
    recs, eq = [], 0
    try:
        for _ in range(300):
            try:
                urllib.request.urlopen("http://127.0.0.1:18323/v1/models", timeout=2); break
            except Exception:
                time.sleep(2)
        for i in pick:
            body = {"model": "lpw01", "messages": [{"role": "user", "content": probs[i]["prompt"]}], "temperature": 0, "max_tokens": 1536, "return_token_ids": True}
            r = json.loads(urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:18323/v1/chat/completions", data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}), timeout=600).read())
            c = r["choices"][0]
            eq += (c["message"].get("content") or "") == (arch[i]["content"] or "") and (c["message"].get("reasoning_content") or "") == (arch[i].get("reasoning") or "")
            recs.append({"id": i, "prompt": r["prompt_token_ids"], "output": c["token_ids"], "stop": c["stop_token_id"], "finish": c["finish_reason"], "usage": r["usage"]})
    finally:
        p.terminate()
        try:
            p.wait(60)
        except Exception:
            p.kill()
    stops = sorted({r["stop"] for r in recs})
    check("samples text equals the archive", eq == len(recs) == 32, "%d of %d" % (eq, len(recs)))
    check("samples stop token", len(stops) == 1 and stops[0] is not None and all(r["finish"] == "stop" for r in recs), stops)
    check("samples counts", all(len(r["output"]) == r["usage"]["completion_tokens"] and len(r["prompt"]) == r["usage"]["prompt_tokens"] for r in recs))
    json.dump(recs, open(out, "w"))
    print("completion tokens total %d, longest sequence %d" % (sum(len(r["output"]) for r in recs), max(len(r["prompt"]) + len(r["output"]) + 1 for r in recs)))


# ---- training ----------------------------------------------------------------------------------------------------

def masked_loss(model, hidden, seq, n_prompt, chunk=64):
    """Completion-only cross-entropy (the first predicted token is the first output token), chunked and checkpointed."""
    h, y = hidden[0, n_prompt - 1:-1], seq[0, n_prompt:]

    def piece(hh, yy):
        return F.cross_entropy(model.logit_softcap(model.lm_head(hh).float()), yy, reduction="sum")
    total = hidden.new_zeros((), dtype=torch.float32)
    for a in range(0, h.shape[0], chunk):
        total = total + checkpoint(piece, h[a:a + chunk], y[a:a + chunk], use_reentrant=False)
    return total / y.numel()


def load(path, passes):
    torch.manual_seed(20261206)
    model = L.load_text_model(path, passes=passes)
    params = L.attach_lora(model)
    g = torch.Generator("cuda").manual_seed(1)
    with torch.no_grad():
        for p in params:
            if p.shape[0] != 8:
                p.normal_(0, 1e-3, generator=g)
    model.train()
    model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
    return model, params


def full_hash(model):
    h = hashlib.sha256()
    for n, p in sorted(list(model.named_parameters()) + list(model.named_buffers())):
        if not p.requires_grad:
            h.update(n.encode()); h.update(p.detach().contiguous().cpu().reshape(-1).view(torch.uint8).numpy().tobytes())
    for i, layer in enumerate(model.model.layers):
        for proj in ("w13", "w2"):
            w = getattr(layer.mlp.experts, proj)
            for t in (w.codes, w.scales) + ((w.factor,) if w.factor is not None else ()):
                h.update(("%d%s" % (i, proj)).encode()); h.update(t.detach().contiguous().cpu().reshape(-1).view(torch.uint8).numpy().tobytes())
    return h.hexdigest()


class Peak:
    def __enter__(self):
        self.peak, self.stop = 0, threading.Event()

        def run():
            while not self.stop.is_set():
                o = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"], capture_output=True, text=True).stdout.split()
                self.peak = max(self.peak, int(o[0]))
                time.sleep(0.3)
        self.th = threading.Thread(target=run, daemon=True); self.th.start()
        return self

    def __exit__(self, *a):
        self.stop.set(); self.th.join()


def mem_gate(peak):
    total = int(subprocess.run(["nvidia-smi", "--query-gpu=memory.total", "--format=csv,noheader,nounits"], capture_output=True, text=True).stdout.split()[0])
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024
    check("memory", total - peak >= 2048 and rss <= 49152, "device peak %d MiB of %d (headroom %d), RSS %d MiB, torch max reserved %.2f GiB" %
          (peak, total, total - peak, rss, torch.cuda.max_memory_reserved() / 2**30))


def to_seq(r):
    return torch.tensor([r["prompt"] + r["output"] + [r["stop"]]], device="cuda"), len(r["prompt"])


def probe(model, params, rec):
    """loss, logits at 4 positions and LoRA gradients of one sample (for the reload comparison)."""
    seq, n = to_seq(rec)
    model.eval()
    with torch.no_grad():
        h = L.forward_hidden(model, seq)
        logits = model.logit_softcap(model.lm_head(h[0]).float())
        pos = [n - 1, n, (n + seq.shape[1]) // 2, seq.shape[1] - 2]
        logits = logits[pos].cpu()
    model.train()
    for p in params:
        p.grad = None
    loss = masked_loss(model, L.forward_hidden(model, seq), seq, n)
    loss.backward()
    return {"loss": float(loss), "logits": logits, "grads": [p.grad.detach().float().cpu() for p in params]}


def train(path, sfile, passes, out):
    recs = json.load(open(sfile))
    model, params = load(path, passes)
    # masked loss check (bf16, one sample)
    seq, n = to_seq(recs[0])
    with torch.no_grad():
        h = L.forward_hidden(model, seq)
        full = F.cross_entropy(model.logit_softcap(model.lm_head(h[0, n - 1:-1]).float()), seq[0, n:])
        mine = masked_loss(model, h, seq, n)
    check("masked chunked loss vs full CE", abs(float(mine) - float(full)) / float(full) <= 1e-5, "%.7f vs %.7f" % (float(mine), float(full)))
    before = full_hash(model)
    start = [p.detach().clone() for p in params]
    opt = torch.optim.AdamW(params, lr=5e-5, betas=(0.9, 0.95), weight_decay=0.0)
    total = sum(len(r["output"]) + 1 for r in recs)
    done, losses = 0, []
    with Peak() as pk:
        for a in range(0, 32, 8):
            t0 = time.time(); acc = 0.0
            win = sum(len(r["output"]) + 1 for r in recs[a:a + 8])
            frac = (done + win / 2) / total
            lr = 5e-5 * (frac / 0.05 if frac < 0.05 else (1 - frac) / 0.95)
            for gparam in opt.param_groups:
                gparam["lr"] = lr
            for r in recs[a:a + 8]:
                seq, n = to_seq(r)
                w = (len(r["output"]) + 1) / win
                loss = masked_loss(model, L.forward_hidden(model, seq), seq, n) * w  # token-weighted within the window
                loss.backward(); acc += float(loss)
            gn = torch.nn.utils.clip_grad_norm_(params, 1.0)
            fin = bool(torch.isfinite(gn)) and acc == acc
            check("step %d finite" % (a // 8), fin, "loss %.5f lr %.3e gradnorm %.4f %.1f s" % (acc, lr, float(gn), time.time() - t0))
            opt.step(); opt.zero_grad(set_to_none=True)
            done += win; losses.append(acc)
        peak = pk.peak
    delta = sum(float((p.detach() - s).norm()) for p, s in zip(params, start))
    check("LoRA changed", delta > 0, "total delta norm %.4e; losses %s" % (delta, ["%.4f" % x for x in losses]))
    check("base bytes unchanged", full_hash(model) == before, before[:16])
    mem_gate(peak)
    d = probe(model, params, recs[0])
    d["lora"] = {n2: p.detach().cpu() for n2, p in model.named_parameters() if p.requires_grad}
    torch.save(d, out)
    print("saved", os.path.getsize(out), "bytes; loss on sample 0 after training %.6f" % d["loss"])


def reload(path, sfile, passes, out):
    recs = json.load(open(sfile))
    d = torch.load(out, weights_only=True)
    model, params = load(path, passes)
    with torch.no_grad():
        for n2, p in model.named_parameters():
            if p.requires_grad:
                p.copy_(d["lora"][n2].to(p.device))
    e = probe(model, params, recs[0])
    rl = abs(e["loss"] - d["loss"]) / abs(d["loss"])
    rlog = float((e["logits"].double() - d["logits"].double()).norm() / d["logits"].double().norm())
    rg = max(float((a.double() - b.double()).norm() / (b.double().norm() + 1e-30)) for a, b in zip(e["grads"], d["grads"]))
    check("reload in a fresh process", rl <= 1e-6 and rlog <= 1e-6 and rg <= 1e-6, "loss rel %.1e, logits rel %.1e (bitwise %s), gradients max per-tensor rel %.1e (bitwise %s)" %
          (rl, rlog, torch.equal(e["logits"], d["logits"]), rg, all(torch.equal(a, b) for a, b in zip(e["grads"], d["grads"]))))


def acc_probe(path, idsf, length, passes):
    ids = json.load(open(idsf))
    ids = ids if isinstance(ids[0], int) else [t for row in ids for t in row]
    model, params = load(path, passes)
    opt = torch.optim.AdamW(params, lr=5e-5, betas=(0.9, 0.95), weight_decay=0.0)
    seqs = [torch.tensor(ids[i * length:(i + 1) * length], device="cuda")[None] for i in range(8)]
    before = full_hash(model)
    times = []
    with Peak() as pk:
        for step in range(25):
            torch.cuda.synchronize(); t0 = time.time(); tot = 0.0
            for s in seqs:
                loss = L.chunked_loss(model, L.forward_hidden(model, s), s) / 8
                loss.backward(); tot += float(loss)
            gn = torch.nn.utils.clip_grad_norm_(params, 1.0)
            if not (bool(torch.isfinite(gn)) and tot == tot):
                FAILS.append("non-finite step %d" % step)
            opt.step(); opt.zero_grad(set_to_none=True)
            torch.cuda.synchronize(); times.append(time.time() - t0)
            print("step %2d loss %.5f gradnorm %.4f %.2f s" % (step, tot, float(gn), times[-1]), flush=True)
        peak = pk.peak
    w = sorted(times[5:])
    print("ACC R%d len %d: 20 timed optimizer steps (accumulation 8) median %.2f s (%.3f s/microbatch), min %.2f max %.2f" % (passes, length, w[10], w[10] / 8, w[0], w[-1]))
    check("base bytes unchanged", full_hash(model) == before)
    mem_gate(peak)


if __name__ == "__main__":
    {"regate": lambda: regate(), "samples": lambda: samples(*sys.argv[2:6]), "train": lambda: train(sys.argv[2], sys.argv[3], int(sys.argv[4]), sys.argv[5]),
     "reload": lambda: reload(sys.argv[2], sys.argv[3], int(sys.argv[4]), sys.argv[5]), "acc": lambda: acc_probe(sys.argv[2], sys.argv[3], int(sys.argv[4]), int(sys.argv[5]))}[MODE]()
    print("RESULT", "FAIL %s" % FAILS if FAILS else "PASS")
    sys.exit(1 if FAILS else 0)

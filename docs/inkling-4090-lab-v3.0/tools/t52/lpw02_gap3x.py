#!/usr/bin/env python3
"""T52 LPW02 gap3 decisive control (v3.0.74; gates in gap3x_contract.json, committed before any run).

Four cross-entropy arms on the same bf16 body forward (same weights, input, routing, LoRA and optimizer state):
  A  bf16 head, one full CE          (gap3 v1 reference)
  B  bf16 head, chunks of 64 rows    (the current training path, lpw_model.chunked_loss / lpw02_final.masked_loss)
  C  FP32 head + CE, chunks of 64    (candidate; the head GEMM and dL/dh in FP32, W stays bf16 in memory)
  D  FP32 head + CE, one full CE     (reference for C: same precision, no chunking)
usage: lpw02_gap3x.py loc MODEL IDS OUT.json                (gap3 v1 state: lpw02_gaps.setup, checkpoint default passes)
       lpw02_gap3x.py main MODEL IDS SAMPLES.json OUT.json   (R = 1 as LPW03's students, LoRA as lpw02_gaps.setup)
LPW_CHUNK=4 as in lpw02_final."""
import json
import subprocess
import sys
import threading
import time

import torch
import torch.nn.functional as F
from torch.utils.checkpoint import checkpoint

import lpw02_gaps as G
import lpw_model as L

torch.backends.cuda.matmul.allow_tf32 = False
torch.backends.cudnn.allow_tf32 = False
FAILS, NOTES = [], {}
SLICE = 16384
ARMS = ("A", "B", "C", "D")


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name, detail, flush=True)
    if not ok:
        FAILS.append(name)


def rel(a, b):
    return float((a.double() - b.double()).norm() / (b.double().norm() + 1e-300))


def cos64(a, b):
    a, b = a.double(), b.double()
    return float((a @ b) / (a.norm() * b.norm() + 1e-300))


class Head32(torch.autograd.Function):
    """logits = h.float() @ W.float().T in vocab slices; dL/dh summed in FP32 over the same slices, then cast to h's dtype."""

    @staticmethod
    def forward(ctx, h, w):
        h32 = h.float()
        out = torch.empty(h.shape[0], w.shape[0], device=h.device, dtype=torch.float32)
        for a in range(0, w.shape[0], SLICE):
            out[:, a:a + SLICE] = h32 @ w[a:a + SLICE].float().T
        ctx.save_for_backward(w)
        ctx.hdtype = h.dtype
        return out

    @staticmethod
    def backward(ctx, g):
        (w,) = ctx.saved_tensors
        gh = torch.zeros(g.shape[0], w.shape[1], device=g.device, dtype=torch.float32)
        for a in range(0, w.shape[0], SLICE):
            gh += g[:, a:a + SLICE] @ w[a:a + SLICE].float()
        return gh.to(ctx.hdtype), None


def ce_rows(model, hh, yy, head32):
    logits = Head32.apply(hh, model.lm_head.weight) if head32 else model.lm_head(hh).float()
    return F.cross_entropy(model.logit_softcap(logits), yy, reduction="sum")


def arm_loss(arm, model, hidden, seq, n, drop=None):
    """Mean CE of the rows that predict seq[n:] (n = 1: every next token); drop: one answer row left out (control)."""
    h, y = hidden[0, n - 1:-1], seq[0, n:]
    if drop is not None:
        keep = [i for i in range(y.shape[0]) if i != drop % y.shape[0]]
        h, y = h[keep], y[keep]
    head32 = arm in ("C", "D")
    if arm in ("A", "D"):
        total = ce_rows(model, h, y, head32)
    else:
        total = hidden.new_zeros((), dtype=torch.float32)
        for a in range(0, h.shape[0], 64):
            total = total + checkpoint(ce_rows, model, h[a:a + 64], y[a:a + 64], head32, use_reentrant=False)
    return total / seq[0, n:].numel()


def grads(model, params, seq, n, arm, **kw):
    for p in params:
        p.grad = None
    loss = arm_loss(arm, model, L.forward_hidden(model, seq), seq, n, **kw)
    loss.backward()
    return float(loss), torch.cat([p.grad.detach().float().reshape(-1) for p in params]).cpu()


class Peak:
    def __enter__(self):
        self.peak, self.stop = 0, threading.Event()

        def run():
            while not self.stop.is_set():
                o = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"], capture_output=True, text=True).stdout.split()
                self.peak = max(self.peak, int(o[0]))
                time.sleep(0.2)
        self.th = threading.Thread(target=run, daemon=True)
        self.th.start()
        return self

    def __exit__(self, *a):
        self.stop.set()
        self.th.join()


def localize(model, params, idsf):
    """gap3 v1 state (G.setup, LoRA seed 2, 256 tokens, every next token): dL/dh and LoRA gradients per arm (measured)."""
    G.lora_init(params, 2)
    ids = G.real_ids(idsf, 256)
    with torch.no_grad():
        h0 = L.forward_hidden(model, ids)
    gh = {}
    for arm in ARMS:
        h = h0.detach().clone().requires_grad_(True)
        (g,) = torch.autograd.grad(arm_loss(arm, model, h, ids, 1), h)
        gh[arm] = g.float().cpu()
    # Head32 against plain autograd with a materialized FP32 weight (FP32 input, so no bf16 cast hides a wrong backward)
    h32 = h0[0, :-1].detach().float().requires_grad_(True)
    y = ids[0, 1:]
    la = F.cross_entropy(model.logit_softcap(Head32.apply(h32, model.lm_head.weight)), y)
    (ga,) = torch.autograd.grad(la, h32)
    with torch.no_grad():
        w32 = model.lm_head.weight.float()
    lb = F.cross_entropy(model.logit_softcap(F.linear(h32, w32)), y)
    (gb,) = torch.autograd.grad(lb, h32)
    del w32
    torch.cuda.empty_cache()
    check("self-check: Head32 equals a plain FP32 head (loss rel <= 1e-6, dL/dh rel <= 1e-5, FP32 input)",
          abs(float(la) - float(lb)) / float(lb) <= 1e-6 and rel(ga, gb) <= 1e-5, "loss rel %.2e, dL/dh rel %.2e" % (abs(float(la) - float(lb)) / float(lb), rel(ga, gb)))
    lg = {arm: grads(model, params, ids, 1, arm) for arm in ARMS}
    for p in params:
        p.grad = None
    ref = L.chunked_loss(model, L.forward_hidden(model, ids), ids, chunk=64)
    ref.backward()
    gref = torch.cat([p.grad.detach().float().reshape(-1) for p in params]).cpu()
    check("self-check: arm B equals lpw_model.chunked_loss (loss and LoRA gradient bitwise)",
          float(ref) == lg["B"][0] and torch.equal(gref, lg["B"][1]))
    out = {}
    for arm in ARMS:
        out[arm] = {"dLdh_rel_vs_D": rel(gh[arm], gh["D"]), "lora_rel_vs_D": rel(lg[arm][1], lg["D"][1]), "lora_cos64_vs_D": cos64(lg[arm][1], lg["D"][1]),
                    "lora_rel_vs_A": rel(lg[arm][1], lg["A"][1]), "loss": lg[arm][0]}
        print("LOC %s: dL/dh rel vs D %.3e; LoRA rel vs D %.3e (cos64 %.12f), vs A %.3e; loss %.7f" %
              (arm, out[arm]["dLdh_rel_vs_D"], out[arm]["lora_rel_vs_D"], out[arm]["lora_cos64_vs_D"], out[arm]["lora_rel_vs_A"], out[arm]["loss"]), flush=True)
    NOTES["localize"] = out


def to_seq(r):
    return torch.tensor([r["prompt"] + r["output"] + [r["stop"]]], device="cuda"), len(r["prompt"])


def main_samples(model, params, recs):
    G.lora_init(params, 3)
    opt = torch.optim.AdamW(params, lr=5e-5, betas=(0.9, 0.95), weight_decay=0.0)
    per = {arm: [] for arm in ARMS}
    loss_c, loss_d = [], []
    upd = []
    det = []
    for w in range(4):
        win = recs[8 * w:8 * w + 8]
        tok = sum(len(r["output"]) + 1 for r in win)
        state_p = [p.detach().clone() for p in params]
        state_o = {k: v for k, v in opt.state_dict().items()}
        state_o = __import__("copy").deepcopy(state_o)
        deltas = {}
        for arm in ARMS:
            for p, s in zip(params, state_p):
                with torch.no_grad():
                    p.copy_(s)
            opt.load_state_dict(__import__("copy").deepcopy(state_o))
            acc = None
            for i, r in enumerate(win):
                seq, n = to_seq(r)
                lo, g = grads(model, params, seq, n, arm)
                per[arm].append(g)
                if arm == "C":
                    loss_c.append(lo)
                if arm == "D":
                    loss_d.append(lo)
                if arm == "B" and w == 0:
                    det.append(rel(grads(model, params, seq, n, "B")[1], g))
                wt = (len(r["output"]) + 1) / tok
                acc = g * wt if acc is None else acc + g * wt
            off = 0
            for p in params:
                k = p.numel()
                p.grad = acc[off:off + k].view_as(p).to(device=p.device, dtype=p.dtype)
                off += k
            torch.nn.utils.clip_grad_norm_(params, 1.0)
            opt.step()
            opt.zero_grad(set_to_none=True)
            deltas[arm] = torch.cat([(p.detach().float() - s.float()).reshape(-1) for p, s in zip(params, state_p)]).cpu()
        # D ran last: params and optimizer now hold the reference step, the shared state for the next window
        if w > 0:
            u = {arm: rel(deltas[arm], deltas["D"]) for arm in ("A", "B", "C")}
            upd.append(u)
            print("UPD window %d (step %d from a shared state): rel vs D A %.3e B %.3e C %.3e" % (w, w + 1, u["A"], u["B"], u["C"]), flush=True)
    # per-sample gradient comparisons (each arm stored 32 in window order, A B C D per window)
    ga = {arm: per[arm] for arm in ARMS}
    rows = []
    for i in range(32):
        d = ga["D"][i]
        rows.append({arm: rel(ga[arm][i], d) for arm in ("A", "B", "C")} | {"loss_rel_CD": abs(loss_c[i] - loss_d[i]) / loss_d[i], "cos64_CD": cos64(ga["C"][i], d)})
    return rows, upd, det, loss_c, loss_d


def memory(model, params, idsf):
    ids = G.real_ids(idsf, 1024)
    res = {}
    for arm in ("B", "C"):
        grads(model, params, ids, 1, arm)
        torch.cuda.synchronize()
        torch.cuda.empty_cache()
        torch.cuda.reset_peak_memory_stats()
        t0 = time.time()
        with Peak() as pk:
            grads(model, params, ids, 1, arm)
            torch.cuda.synchronize()
        res[arm] = {"device_peak_mib": pk.peak, "torch_max_alloc_gib": torch.cuda.max_memory_allocated() / 2**30,
                    "torch_max_reserved_gib": torch.cuda.max_memory_reserved() / 2**30, "seconds": time.time() - t0}
        print("MEM %s 1024 tokens: device peak %d MiB, torch max allocated %.2f GiB, reserved %.2f GiB, %.2f s" %
              (arm, pk.peak, res[arm]["torch_max_alloc_gib"], res[arm]["torch_max_reserved_gib"], res[arm]["seconds"]), flush=True)
    total = int(subprocess.run(["nvidia-smi", "--query-gpu=memory.total", "--format=csv,noheader,nounits"], capture_output=True, text=True).stdout.split()[0])
    return res, total


def setup1(path):
    """lpw02_gaps.setup at one pass (the R_L = 1 students of LPW03's first round)."""
    torch.manual_seed(20261201)
    model = L.load_text_model(path, passes=1)
    params = L.attach_lora(model)
    model.train()
    model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
    return model, params


def main_loc():
    path, idsf, out = sys.argv[2:5]
    model, params = G.setup(path)
    assert model.lm_head.bias is None
    localize(model, params, idsf)
    json.dump({"localize": NOTES["localize"], "fails": FAILS, "passes": model.config.loop_num_passes}, open(out, "w"), indent=1)
    print("loop passes", model.config.loop_num_passes)
    print("RESULT", "FAIL %s" % FAILS if FAILS else "MEASURED (self-checks pass)")
    sys.exit(1 if FAILS else 0)


def main():
    path, idsf, sfile, out = sys.argv[2:6]
    recs = json.load(open(sfile))
    assert len(recs) == 32
    model, params = setup1(path)
    assert model.lm_head.bias is None and model.config.loop_num_passes == 1
    rows, upd, det, loss_c, loss_d = main_samples(model, params, recs)
    seq, n = to_seq(recs[0])
    # Control amended 2026-12-02 before run 2 (gap3x_contract.json "amendment_run2"): run 1 dropped the last
    # answer row, whose target is the stop token after the end marker (CE near zero), so it could not fail.
    with torch.no_grad():
        hid = L.forward_hidden(model, seq)
        y0 = seq[0, n:]
        ce0 = F.cross_entropy(model.logit_softcap(Head32.apply(hid[0, n - 1:-1], model.lm_head.weight)), y0, reduction="none")
    order = sorted(range(y0.shape[0]), key=lambda i: float(ce0[i]))
    mid = order[len(order) // 2]
    del hid
    l_drop, _ = grads(model, params, seq, n, "C", drop=mid)
    l_last, _ = grads(model, params, seq, n, "C", drop=-1)
    l_ref, _ = grads(model, params, seq, n, "D")
    print("REPORT run-1 control (last answer row, target %d, D CE %.3e): rel %.2e" % (int(y0[-1]), float(ce0[-1]), abs(l_last - l_ref) / l_ref))
    check("control: C with the median-CE answer row dropped is rejected by the loss gate", abs(l_drop - l_ref) / l_ref > 1e-5,
          "row %d of %d, target %d, D CE %.3e, rel %.2e" % (mid, y0.shape[0], int(y0[mid]), float(ce0[mid]), abs(l_drop - l_ref) / l_ref))
    check("precondition: B repeated on window 0 is deterministic (rel <= 1e-6)", max(det) <= 1e-6, "max rel %.2e" % max(det))
    pre_ok = not FAILS
    power = max(r["B"] for r in rows)
    print("power: max per-sample LoRA rel B vs D %.3e (G1 needs > 1e-3: the comparison must be able to fail)" % power)
    worst_g = max(r["C"] for r in rows)
    worst_l = max(r["loss_rel_CD"] for r in rows)
    g1_samples = worst_g <= 1e-3 and worst_l <= 1e-5
    g1_upd = all(u["C"] <= 1e-3 for u in upd)
    mem, total = memory(model, params, idsf)
    g1_mem = total - mem["C"]["device_peak_mib"] >= 2048
    print("G1 samples: max LoRA rel C vs D %.3e (gate 1e-3), max loss rel %.2e (gate 1e-5); min cos64 %.12f" % (worst_g, worst_l, min(r["cos64_CD"] for r in rows)))
    print("G1 updates: C vs D %s (gate 1e-3 each)" % ["%.3e" % u["C"] for u in upd])
    print("G1 memory: C device peak %d of %d MiB, headroom %d (gate >= 2048); B %d" % (mem["C"]["device_peak_mib"], total, total - mem["C"]["device_peak_mib"], mem["B"]["device_peak_mib"]))
    g1 = pre_ok and power > 1e-3 and g1_samples and g1_upd and g1_mem
    med = lambda xs: sorted(xs)[len(xs) // 2]
    mA, mB = med([r["A"] for r in rows]), med([r["B"] for r in rows])
    g2 = pre_ok and mB <= 1.25 * mA and all(u["B"] <= 1.25 * u["A"] for u in upd)
    print("G2: median per-sample rel vs D: A %.3e, B %.3e (gate B <= 1.25 A); updates A %s B %s (gate B <= 1.25 A each)" %
          (mA, mB, ["%.3e" % u["A"] for u in upd], ["%.3e" % u["B"] for u in upd]))
    for i, r in enumerate(rows):
        print("S%02d rel vs D A %.3e B %.3e C %.3e loss_rel_CD %.2e cos64_CD %.12f" % (i, r["A"], r["B"], r["C"], r["loss_rel_CD"], r["cos64_CD"]))
    verdict = "INCONCLUSIVE (a precondition or control failed)" if not pre_ok else ("G1_PASS" if g1 else ("G2_PASS" if g2 else "FAIL"))
    json.dump({"rows": rows, "updates": upd, "determinism": det, "memory": mem, "total_mib": total,
               "power": power, "G1": g1, "G2": g2, "preconditions_ok": pre_ok, "verdict": verdict}, open(out, "w"), indent=1)
    print("RESULT", verdict)
    sys.exit(0 if verdict in ("G1_PASS", "G2_PASS") else 1)


if __name__ == "__main__":
    {"loc": main_loc, "main": main}[sys.argv[1]]()

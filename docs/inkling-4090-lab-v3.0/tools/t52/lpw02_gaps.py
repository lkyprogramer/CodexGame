#!/usr/bin/env python3
"""T52 LPW02 gap fill (v3.0.65). usage: lpw02_gaps.py tiny | reload_save MODEL IDS FILE | reload_load MODEL IDS FILE |
                                        fullce MODEL IDS | freeroute MODEL IDS [LEN]
Gates are in gaps_contract.json (committed before the first run). exit 1 on FAIL."""
import copy
import json
import math
import os
import sys

import torch
import torch.nn.functional as F

import lpw_model as L
from transformers.models.inkling2_loop.configuration_inkling2_loop import Inkling2LoopTextConfig
from transformers.models.inkling2_loop import modeling_inkling2_loop as M
from transformers.models.inkling2_loop.modeling_inkling2_loop import Inkling2LoopForCausalLM

FAILS = []
CFG = dict(vocab_size=256, unpadded_vocab_size=250, hidden_size=64, num_hidden_layers=18, num_attention_heads=4,
           num_key_value_heads=2, head_dim=16, swa_num_attention_heads=4, swa_num_key_value_heads=2, swa_head_dim=16,
           sliding_window_size=64, d_rel=8, rel_extent=64, moe_intermediate_size=32, n_routed_experts=8,
           num_experts_per_tok=2, loop_layer_index_start=6, loop_layer_index_end=12, loop_num_passes=3,
           loop_gate_rank=8, n_layers_per_attn_res_block=6, pad_token_id=None, eos_token_id=0)
CFG_BANK = dict(CFG, num_hidden_layers=24, loop_layer_index_end=18)  # core 6..17 as in A4: the previous pass leaves block states


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name, detail, flush=True)
    if not ok:
        FAILS.append(name)


def rel(a, b):
    return float((a.double() - b.double()).norm() / (b.double().norm() + 1e-30))


# ---- tiny (CPU) -----------------------------------------------------------------------------------------------

def stack_parts(E, N, K, kind, g):
    if kind == "nvfp4":
        codes = torch.randint(0, 256, (E, N, K // 2), dtype=torch.uint8, generator=g)
        scales = (torch.rand(E, N, K // 16, generator=g) * 0.2 + 0.05).to(torch.float8_e4m3fn).view(torch.uint8)
        return {"weight": codes, "weight_scale": scales, "weight_amax": torch.rand(E, generator=g) + 0.5,
                "weight_outer_scale_denominator": torch.tensor([4.0])}
    codes = (torch.randn(E, N, K, generator=g) * 0.5).clamp(-1.5, 1.5).to(torch.float8_e4m3fn).view(torch.uint8)
    scales = torch.randint(124, 130, (E, N, K // 32), dtype=torch.uint8, generator=g)
    return {"weight": codes, "weight_scale": scales}


def build_tiny(cfg=None):
    g = torch.Generator().manual_seed(11)
    config = Inkling2LoopTextConfig(**(cfg or CFG))
    config._attn_implementation = "eager"
    ref = Inkling2LoopForCausalLM(config).float()
    packed = []
    for i, layer in enumerate(ref.model.layers):
        kind = "nvfp4" if i % 2 == 0 else "mxfp8"
        E, D = config.n_routed_experts, config.hidden_size
        p13 = stack_parts(E, 2 * config.moe_intermediate_size, D, kind, g)
        p2 = stack_parts(E, D, config.moe_intermediate_size, kind, g)
        t = L.Tables("cpu")
        w13, w2 = L.ExpertWeights(p13, "cpu", t), L.ExpertWeights(p2, "cpu", t)
        full13 = w13.dense_many(range(E), torch.float32)
        layer.mlp.experts.gate_up_proj.data.copy_(torch.cat([full13[:, 0::2], full13[:, 1::2]], 1))
        layer.mlp.experts.down_proj.data.copy_(w2.dense_many(range(E), torch.float32))
        packed.append((w13, w2))
    pk = copy.deepcopy(ref)
    for layer, (w13, w2) in zip(pk.model.layers, packed):
        pe = L.PackedExperts(config)
        pe.act_fn, pe.w13, pe.w2 = layer.mlp.experts.act_fn, w13, w2
        layer.mlp.experts = pe
    return config, ref, pk


def logits_of(model, ids):
    with torch.no_grad():
        h = L.forward_hidden(model, ids)[0]
        return model.logit_softcap(model.lm_head(h).float())


def gap1(config, ref, pk):
    ids = torch.randint(0, 250, (1, 40), generator=torch.Generator().manual_seed(5))
    init = {}
    for m in (ref, pk):
        for p in m.parameters():
            p.requires_grad_(False)
    ps = {}
    for name, m in (("ref", ref), ("pk", pk)):
        ps[name] = L.attach_lora(m)
    with torch.no_grad():
        for a, b in zip(ps["ref"], ps["pk"]):
            a.normal_(0, 0.01) if a.shape[0] != 8 else None
        for a, b in zip(ps["ref"], ps["pk"]):
            b.copy_(a)
            init[id(a)] = a.detach().clone()
            init[id(b)] = b.detach().clone()
    for opt_name in ("sgd", "adamw"):
        out = {}
        for name, m in (("ref", ref), ("pk", pk)):
            params = ps[name]
            with torch.no_grad():
                for p in params:
                    p.copy_(init[id(p)])
            for p in params:
                p.grad = None
            loss = L.chunked_loss(m, L.forward_hidden(m, ids), ids)
            loss.backward()
            opt = torch.optim.SGD(params, lr=1e-2) if opt_name == "sgd" else torch.optim.AdamW(params, lr=1e-2, betas=(0.9, 0.95), weight_decay=0.0)
            opt.step()
            out[name] = (logits_of(m, ids), float(loss), [p.detach().clone() for p in params])
        r = rel(out["pk"][0], out["ref"][0])
        pr = max(rel(a, b) for a, b in zip(out["pk"][2], out["ref"][2]))
        check("gap1 tiny update output (%s)" % opt_name, r <= 1e-4, "logits rel %.2e (gate 1e-4), updated LoRA max per-tensor rel %.2e" % (r, pr))
    return ids


def gap4(config, ref, pk):
    """Central directional differences per module input."""
    TYPES = ("Inkling2LoopShortConvolution", "Inkling2LoopDynamicShortConvolution", "Inkling2LoopMessageGate",
             "Inkling2LoopMessageAttentionResidual", "Inkling2LoopBlockAttentionResidual", "Inkling2LoopGatedOutputProjection",
             "Inkling2LoopSoftcappedSwiGLU")
    ids = torch.randint(0, 250, (1, 24), generator=torch.Generator().manual_seed(9))
    cap = []
    empty_calls = []
    seen = {}
    handles = []
    for name, mod in ref.named_modules():
        cls = type(mod).__name__
        if cls in TYPES and seen.get(cls, 0) < 2:
            seen[cls] = seen.get(cls, 0) + 1
            def pre(m, args, kwargs, name=name, cls=cls):
                if any(torch.is_tensor(a) and a.numel() == 0 for a in args):
                    empty_calls.append(name); return  # e.g. message block_states before any previous pass exists
                if sum(c[0] == name for c in cap) < 3:  # the first three calls with non-empty inputs
                    cap.append((name, cls, m, tuple(a.detach().clone() if torch.is_tensor(a) else a for a in args),
                                {k: (v.detach().clone() if torch.is_tensor(v) else v) for k, v in kwargs.items()}))
            handles.append(mod.register_forward_pre_hook(pre, with_kwargs=True))
    for p in ref.parameters():
        p.requires_grad_(False)
    with torch.no_grad():
        L.forward_hidden(ref, ids)
    for h in handles:
        h.remove()
    print("calls skipped because an input was empty: %s" % {n: empty_calls.count(n) for n in sorted(set(empty_calls))})
    missing = [t for t in TYPES if t not in {c[1] for c in cap}]
    check("gap4 all module types captured", not missing, "missing %s" % missing)
    results = []
    gen = torch.Generator().manual_seed(123)
    for name, cls, mod, args, kwargs in cap:
        slots = [("arg%d" % i, i, None) for i, a in enumerate(args) if torch.is_tensor(a) and a.is_floating_point()]
        slots += [(k, None, k) for k, v in kwargs.items() if torch.is_tensor(v) and v.is_floating_point()]
        # fixed cotangents
        def call(x, slot):
            a = list(args); kw = dict(kwargs)
            if slot[1] is not None:
                a[slot[1]] = x
            else:
                kw[slot[2]] = x
            o = mod(*a, **kw)
            outs = [t for t in (o if isinstance(o, tuple) else (o,)) if torch.is_tensor(t) and t.is_floating_point()]
            return outs
        with torch.no_grad():
            base_out = call(args[slots[0][1]] if slots and slots[0][1] is not None else kwargs[slots[0][2]], slots[0]) if slots else []
        cots = [torch.randn(o.shape, generator=gen, dtype=torch.float64) for o in base_out]
        for slot in slots:
            x0 = (args[slot[1]] if slot[1] is not None else kwargs[slot[2]]).clone()

            def scalar(x):
                outs = call(x, slot)
                return sum((o.double() * c).sum() for o, c in zip(outs, cots))
            x = x0.clone().requires_grad_(True)
            s = scalar(x)
            if not s.requires_grad:
                results.append((name, cls, slot[0], None, None, "no path"))
                continue
            (g,) = torch.autograd.grad(s, x)
            v = torch.randn(x0.shape, generator=gen, dtype=x0.dtype)
            v = v * (x0.abs().mean() + 1e-3)
            analytic = float((g.double() * v.double()).sum())
            ratios = {}
            for eps in (1e-2, 3e-3):
                with torch.no_grad():
                    fd = float((scalar(x0 + eps * v) - scalar(x0 - eps * v)) / (2 * eps))
                ratios[eps] = fd / analytic if abs(analytic) > 1e-6 else float("nan")
            results.append((name, cls, slot[0], analytic, ratios, ""))
    ok = True
    untested, tested = [], 0
    for name, cls, slot, an, ratios, note in results:
        if an is None:
            print("  %-60s %s input %s: %s" % (name, cls, slot, note)); continue
        r = ratios[1e-2]
        if math.isnan(r):
            untested.append((name, slot))
            print("  %-60s %s input %s: analytic gradient is exactly 0 on this call, NOT TESTED" % (name, cls, slot)); continue
        good = 0.97 <= r <= 1.03
        tested += 1
        ok &= good
        print("  %-60s %s input %s: analytic %.4e ratio eps1e-2 %.4f, 3e-3 %.4f%s" % (name, cls, slot, an, r, ratios[3e-3], "" if good else "  <-- FAIL"), flush=True)
    check("gap4 per-operator input gradients (gate [0.97, 1.03] at eps 1e-2)", ok, "%d (module, input, call) pairs tested, %d not tested (analytic gradient 0): %s" % (tested, len(untested), untested))
    # packed experts, both formats, x and w inputs, routing fixed
    for layer_i in (0, 1):
        pe = pk.model.layers[layer_i].mlp.experts
        E, D, k = pe.num_experts, 64, 2
        N = 32
        x0 = torch.randn(N, D, generator=gen) * 0.5
        idx = torch.stack([torch.randperm(E, generator=gen)[:k] for _ in range(N)])
        w0 = torch.softmax(torch.randn(N, k, generator=gen), -1)
        cot = torch.randn(N, D, generator=gen, dtype=torch.float64)
        x, w = x0.clone().requires_grad_(True), w0.clone().requires_grad_(True)
        y = pe(x, idx, w)
        gx, gw = torch.autograd.grad((y.double() * cot).sum(), (x, w))
        for nm, base, g in (("x", x0, gx), ("w", w0, gw)):
            v = torch.randn(base.shape, generator=gen)
            an = float((g.double() * v.double()).sum())
            eps = 1e-2
            def sc(b):
                with torch.no_grad():
                    out = pe(b if nm == "x" else x0, idx, b if nm == "w" else w0)
                    return float((out.double() * cot).sum())
            fd = (sc(base + eps * v) - sc(base - eps * v)) / (2 * eps)
            r = fd / an
            check("gap4 packed experts layer %d (%s) input %s" % (layer_i, "nvfp4" if pe.w13.nvfp4 else "mxfp8", nm), 0.97 <= r <= 1.03, "ratio %.5f" % r)


def tiny():
    config, ref, pk = build_tiny(CFG_BANK)
    for m in (ref, pk):
        m.eval()
    gap4(config, ref, pk)
    config, ref, pk = build_tiny()
    for m in (ref, pk):
        m.eval()
    gap1(config, ref, pk)


# ---- real A4 ----------------------------------------------------------------------------------------------------

def real_ids(path, n):
    ids = json.load(open(path))
    ids = ids if isinstance(ids[0], int) else [t for row in ids for t in row]
    return torch.tensor(ids[:n], device="cuda")[None]


def lora_init(params, seed):
    g = torch.Generator("cuda").manual_seed(seed)
    with torch.no_grad():
        for p in params:
            p.normal_(0, 1e-3, generator=g) if p.shape[0] != 8 else None


def measure(model, params, ids):
    for p in params:
        p.grad = None
    loss = L.chunked_loss(model, L.forward_hidden(model, ids), ids)
    loss.backward()
    return float(loss), [p.grad.detach().float().clone() for p in params]


def setup(path):
    torch.manual_seed(20261201)
    model = L.load_text_model(path)
    params = L.attach_lora(model)
    model.train()
    model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
    return model, params


POS = (3, 63, 127, 254)


def reload_save(path, idsf, out):
    model, params = setup(path)
    lora_init(params, 1)
    ids = real_ids(idsf, 256 * 4)
    opt = torch.optim.AdamW(params, lr=5e-5, betas=(0.9, 0.95), weight_decay=0.0)
    for step in range(3):
        s = ids[:, step * 256:(step + 1) * 256]
        loss = L.chunked_loss(model, L.forward_hidden(model, s), s)
        loss.backward()
        torch.nn.utils.clip_grad_norm_(params, 1.0)
        opt.step(); opt.zero_grad(set_to_none=True)
        print("step", step, "loss %.5f" % float(loss), flush=True)
    ev = ids[:, 3 * 256:4 * 256]
    model.eval()
    with torch.no_grad():
        logits = logits_of(model, ev)[list(POS)].cpu()
        loss = L.chunked_loss(model, L.forward_hidden(model, ev), ev).item()
    model.train()
    _, grads = measure(model, params, ev)
    torch.save({"lora": {n: p.detach().cpu() for n, p in model.named_parameters() if p.requires_grad},
                "logits": logits, "loss": loss, "grads": [g.cpu() for g in grads]}, out)
    print("SAVED loss %.6f, file %d bytes" % (loss, os.path.getsize(out)), flush=True)


def reload_load(path, idsf, out):
    d = torch.load(out, weights_only=True)
    model, params = setup(path)
    with torch.no_grad():
        for n, p in model.named_parameters():
            if p.requires_grad:
                p.copy_(d["lora"][n].to(p.device))
    ids = real_ids(idsf, 256 * 4)
    ev = ids[:, 3 * 256:4 * 256]
    model.eval()
    with torch.no_grad():
        logits = logits_of(model, ev)[list(POS)].cpu()
        loss = L.chunked_loss(model, L.forward_hidden(model, ev), ev).item()
    model.train()
    _, grads = measure(model, params, ev)
    rl = abs(loss - d["loss"]) / abs(d["loss"])
    rlog = rel(logits, d["logits"])
    per = [rel(a.cpu(), b) for a, b in zip(grads, d["grads"])]
    rg = max(per)
    check("gap2 reload in a fresh process", rl <= 1e-6 and rlog <= 1e-6 and rg <= 1e-6,
          "loss %.8f vs %.8f (rel %.1e), logits rel %.1e (bitwise equal %s), gradients max per-tensor rel %.1e (bitwise equal %s)" %
          (loss, d["loss"], rl, rlog, torch.equal(logits, d["logits"]), rg, all(torch.equal(a.cpu(), b) for a, b in zip(grads, d["grads"]))))


def fullce(path, idsf):
    model, params = setup(path)
    lora_init(params, 2)
    ids = real_ids(idsf, 256)
    loss_c, g_c = measure(model, params, ids)
    for p in params:
        p.grad = None
    h = L.forward_hidden(model, ids)
    logits = model.logit_softcap(model.lm_head(h[0, :-1]).float())
    loss_f = F.cross_entropy(logits, ids[0, 1:], reduction="mean")
    loss_f.backward()
    g_f = [p.grad.detach().float().clone() for p in params]
    va, vb = torch.cat([x.reshape(-1) for x in g_c]), torch.cat([x.reshape(-1) for x in g_f])
    r, c = float((va - vb).norm() / vb.norm()), float(F.cosine_similarity(va, vb, 0))
    rl = abs(loss_c - float(loss_f)) / abs(float(loss_f))
    check("gap3 chunked loss vs independent full cross-entropy", rl <= 1e-5 and r <= 1e-3 and c >= 0.9999,
          "loss %.6f vs %.6f (rel %.1e), LoRA gradient rel %.2e cosine %.6f (body checkpointing on in both; only the cross-entropy part differs)" % (loss_c, float(loss_f), rl, r, c))


def freeroute(path, idsf, LEN=64):
    model, params = setup(path)
    lora_init(params, 3)
    ids = real_ids(idsf, LEN)
    Router = type(model.model.layers[0].mlp.gate)
    original = Router.forward
    log_routes = []

    def rec(self, hidden_states):
        logits, w, idx = original(self, hidden_states)
        log_routes.append(idx.detach().clone())
        return logits, w, idx
    Router.forward = rec
    loss_b, g_b = measure(model, params, ids)
    routes_b = [r.clone() for r in log_routes]; log_routes.clear()
    loss_b2, g_b2 = measure(model, params, ids)
    routes_b2 = [r.clone() for r in log_routes]; log_routes.clear()
    print("bf16 repeat: loss equal %s, routes equal %s, gradient equal %s" %
          (loss_b == loss_b2, all(torch.equal(a, b) for a, b in zip(routes_b, routes_b2)), all(torch.equal(a, b) for a, b in zip(g_b, g_b2))))
    model.float()
    torch.cuda.empty_cache()
    loss_f, g_f = measure(model, params, ids)
    routes_f = [r.clone() for r in log_routes]
    Router.forward = original
    flips = sum(int((torch.sort(a, -1).values != torch.sort(b, -1).values).sum()) for a, b in zip(routes_b, routes_f))
    n = sum(r.numel() for r in routes_b)
    va, vb = torch.cat([x.reshape(-1) for x in g_b]), torch.cat([x.reshape(-1) for x in g_f])
    per = [rel(a, b) for a, b in zip(g_b, g_f)]
    per.sort()
    print("FREE ROUTING (measurement only): bf16 loss %.6f, FP32 loss %.6f; route entries differing (sorted top-k sets) %d of %d (%.4f%%)" % (loss_b, loss_f, flips, n, 100 * flips / n))
    print("gradients bf16 vs FP32: rel %.4f, cosine %.6f, per-tensor rel median %.4f, p90 %.4f, max %.4f (frozen-routing figure published before was 0.0233)" %
          (float((va - vb).norm() / vb.norm()), float(F.cosine_similarity(va, vb, 0)), per[len(per) // 2], per[int(len(per) * 0.9)], per[-1]))


if __name__ == "__main__":
    mode = sys.argv[1]
    if mode == "tiny":
        tiny()
    elif mode == "reload_save":
        reload_save(sys.argv[2], sys.argv[3], sys.argv[4])
    elif mode == "reload_load":
        reload_load(sys.argv[2], sys.argv[3], sys.argv[4])
    elif mode == "fullce":
        fullce(sys.argv[2], sys.argv[3])
    elif mode == "freeroute":
        freeroute(sys.argv[2], sys.argv[3], int(sys.argv[4]) if len(sys.argv) > 4 else 64)
    else:
        raise SystemExit(__doc__)
    if FAILS:
        print("RESULT FAIL", FAILS)
    elif mode in ("tiny", "reload_load", "fullce"):
        print("RESULT PASS")
    sys.exit(1 if FAILS else 0)

#!/usr/bin/env python3
"""T52 LPW02 gap reruns (v3.0.67). usage: lpw02_gaps2.py tiny | tiny64 | ce32 MODEL IDS | fullce MODEL IDS | routes MODEL IDS | causal MODEL IDS
Gates are in gaps2_contract.json (committed with this script, before any run). exit 1 on FAIL."""
import math
import re
import sys

import torch
import torch.nn.functional as F

import lpw02_gaps as G
import lpw_model as L

check, rel = G.check, G.rel


# ---- tiny ---------------------------------------------------------------------------------------------------------

def gap1(config, ref, pk):
    ids = torch.randint(0, 250, (1, 40), generator=torch.Generator().manual_seed(5))
    for m in (ref, pk):
        for p in m.parameters():
            p.requires_grad_(False)
    ps = {n: L.attach_lora(m) for n, m in (("ref", ref), ("pk", pk))}
    with torch.no_grad():
        for a in ps["ref"]:
            if a.shape[0] != 8:
                a.normal_(0, 0.01)
        for a, b in zip(ps["ref"], ps["pk"]):
            b.copy_(a)
    init = [p.detach().clone() for p in ps["ref"]]

    def stepped(model, params, opt_name, lr):
        with torch.no_grad():
            for p, s in zip(params, init):
                p.copy_(s)
        for p in params:
            p.grad = None
        L.chunked_loss(model, L.forward_hidden(model, ids), ids).backward()
        opt = torch.optim.SGD(params, lr=lr) if opt_name == "sgd" else torch.optim.AdamW(params, lr=lr, betas=(0.9, 0.95), weight_decay=0.0)
        opt.step()
        return G.logits_of(model, ids), [p.detach().clone() for p in params]
    for opt_name in ("sgd", "adamw"):
        base, bp = stepped(ref, ps["ref"], opt_name, 1e-2)
        out, pp = stepped(pk, ps["pk"], opt_name, 1e-2)
        wrong, _ = stepped(pk, ps["pk"], opt_name, 2e-2)
        check("gap1 tiny update output (%s)" % opt_name, rel(out, base) <= 1e-4, "logits rel %.3e (gate 1e-4), LoRA max per-tensor rel %.3e" %
              (rel(out, base), max(rel(a, b) for a, b in zip(pp, bp))))
        check("gap1 control (%s): lr 2e-2 is rejected" % opt_name, rel(wrong, base) > 1e-4, "logits rel %.3e" % rel(wrong, base))


def gap4(config, ref, pk):
    TYPES = ("Inkling2LoopShortConvolution", "Inkling2LoopDynamicShortConvolution", "Inkling2LoopMessageGate",
             "Inkling2LoopMessageAttentionResidual", "Inkling2LoopBlockAttentionResidual", "Inkling2LoopGatedOutputProjection",
             "Inkling2LoopSoftcappedSwiGLU")
    ids = torch.randint(0, 250, (1, 24), generator=torch.Generator().manual_seed(9))
    cap, seen, handles, empty = [], set(), [], []
    for name, mod in ref.named_modules():
        pos = (type(mod).__name__, re.sub(r"\.layers\.\d+\.", ".layers.N.", name))
        if pos[0] in TYPES and pos not in seen:
            seen.add(pos)

            def pre(m, args, kwargs, name=name, pos=pos):
                if any(torch.is_tensor(a) and a.numel() == 0 for a in args):
                    empty.append(name); return
                if sum(c[0] == name for c in cap) < 3:
                    cap.append((name, pos, m, tuple(a.detach().clone() if torch.is_tensor(a) else a for a in args),
                                {k: (v.detach().clone() if torch.is_tensor(v) else v) for k, v in kwargs.items()}))
            handles.append(mod.register_forward_pre_hook(pre, with_kwargs=True))
    for p in ref.parameters():
        p.requires_grad_(False)
    with torch.no_grad():
        L.forward_hidden(ref, ids)
    for h in handles:
        h.remove()
    got = {c[1] for c in cap}
    print("positions captured:"); [print("  %s %s" % p) for p in sorted(got)]
    check("gap4 all module types captured", not [t for t in TYPES if t not in {p[0] for p in got}])
    missing = [p for p in seen if p not in got]
    print("positions with no usable call: %s" % sorted(missing))
    gen = torch.Generator().manual_seed(123)

    def slots_of(args, kwargs):
        return [("arg%d" % i, i, None) for i, a in enumerate(args) if torch.is_tensor(a) and a.is_floating_point()] + \
               [(k, None, k) for k, v in kwargs.items() if torch.is_tensor(v) and v.is_floating_point()]

    def call(mod, args, kwargs, x, slot):
        a, kw = list(args), dict(kwargs)
        if slot[1] is not None:
            a[slot[1]] = x
        else:
            kw[slot[2]] = x
        o = mod(*a, **kw)
        return [t for t in (o if isinstance(o, tuple) else (o,)) if torch.is_tensor(t) and t.is_floating_point()]
    tested, bad, zero, ctl_ok, ctl_n = 0, [], [], 0, 0
    for name, pos, mod, args, kwargs in cap:
        for slot in slots_of(args, kwargs):
            x0 = (args[slot[1]] if slot[1] is not None else kwargs[slot[2]]).clone()
            with torch.no_grad():
                cots = [torch.randn(o.shape, generator=gen, dtype=torch.float64) for o in call(mod, args, kwargs, x0, slot)]

            def scalar(x):
                return sum((o.double() * c).sum() for o, c in zip(call(mod, args, kwargs, x, slot), cots))
            x = x0.clone().requires_grad_(True)
            s = scalar(x)
            if not s.requires_grad:
                print("  %-56s %s: no path" % (name, slot[0])); continue
            (g,) = torch.autograd.grad(s, x)
            xc = x0.clone().requires_grad_(True)
            (gc,) = torch.autograd.grad(scalar(0.9 * xc.detach() + 0.1 * xc), xc)
            v = torch.randn(x0.shape, generator=gen, dtype=x0.dtype) * (x0.abs().mean() + 1e-3)
            an, anc = float((g.double() * v.double()).sum()), float((gc.double() * v.double()).sum())
            with torch.no_grad():
                fd = float((scalar(x0 + 1e-2 * v) - scalar(x0 - 1e-2 * v)) / 2e-2)
            if abs(an) <= 1e-6:
                zero.append((name, slot[0])); print("  %-56s %s: analytic %.1e, NOT TESTED" % (name, slot[0], an)); continue
            r = fd / an
            tested += 1
            ok = 0.97 <= r <= 1.03
            if not ok:
                bad.append((name, slot[0], r))
            ctl_n += 1
            ctl_ok += not (0.97 <= (fd / anc if anc else math.inf) <= 1.03)
            print("  %-56s %s: analytic %.4e ratio %.4f%s" % (name, slot[0], an, r, "" if ok else "  <-- FAIL"), flush=True)
    check("gap4 per-operator input gradients", not bad, "%d tested, %d with zero analytic gradient %s, failing %s" % (tested, len(zero), zero[:4], bad[:4]))
    check("gap4 control: scaled backward path rejected everywhere", ctl_ok == ctl_n and ctl_n > 0, "%d of %d" % (ctl_ok, ctl_n))
    G.FAILS  # shared list


def experts(pk):
    gen = torch.Generator().manual_seed(321)
    for layer_i in (0, 1):
        pe = pk.model.layers[layer_i].mlp.experts
        E, D, k, N = pe.num_experts, 64, 2, 32
        x0 = torch.randn(N, D, generator=gen) * 0.5
        idx = torch.stack([torch.randperm(E, generator=gen)[:k] for _ in range(N)])
        w0 = torch.softmax(torch.randn(N, k, generator=gen), -1)
        cot = torch.randn(N, D, generator=gen, dtype=torch.float64)
        x, w = x0.clone().requires_grad_(True), w0.clone().requires_grad_(True)
        gx, gw = torch.autograd.grad((pe(x, idx, w).double() * cot).sum(), (x, w))
        for nm, base, g in (("x", x0, gx), ("w", w0, gw)):
            v = torch.randn(base.shape, generator=gen)
            an = float((g.double() * v.double()).sum())

            def sc(b):
                with torch.no_grad():
                    return float((pe(b if nm == "x" else x0, idx, b if nm == "w" else w0).double() * cot).sum())
            fd = (sc(base + 1e-2 * v) - sc(base - 1e-2 * v)) / 2e-2
            check("gap4 packed experts %s input %s" % ("nvfp4" if pe.w13.nvfp4 else "mxfp8", nm), 0.97 <= fd / an <= 1.03, "ratio %.5f" % (fd / an))
            check("gap4 packed experts %s input %s control" % ("nvfp4" if pe.w13.nvfp4 else "mxfp8", nm), not 0.97 <= fd / (0.1 * an) <= 1.03)


def tiny():
    torch.use_deterministic_algorithms(True)
    torch.set_num_threads(4)
    torch.manual_seed(20261202)
    config, ref, pk = G.build_tiny(G.CFG_BANK)
    ref.eval(); pk.eval()
    gap4(config, ref, pk)
    experts(pk)
    torch.manual_seed(20261203)
    config, ref, pk = G.build_tiny()
    ref.eval(); pk.eval()
    gap1(config, ref, pk)


# ---- real A4 -----------------------------------------------------------------------------------------------------

def fullce(path, idsf):
    model, params = G.setup(path)
    G.lora_init(params, 2)
    ids = G.real_ids(idsf, 256)

    def grads(fn):
        for p in params:
            p.grad = None
        loss = fn(); loss.backward()
        return float(loss), torch.cat([p.grad.detach().float().reshape(-1) for p in params]).cpu()

    def full():
        h = L.forward_hidden(model, ids)
        return F.cross_entropy(model.logit_softcap(model.lm_head(h[0, :-1]).float()), ids[0, 1:])
    lf, gf = grads(full)
    for chunk in (64, 100):
        lc, gc = grads(lambda: L.chunked_loss(model, L.forward_hidden(model, ids), ids, chunk=chunk))
        n = len(range(0, 255, chunk))
        check("gap3 chunked (chunk %d, %d chunks) vs independent full CE" % (chunk, n),
              abs(lc - lf) / lf <= 1e-5 and rel(gc, gf) <= 1e-3 and float(F.cosine_similarity(gc, gf, 0)) >= 0.9999,
              "loss %.7f vs %.7f (rel %.2e), gradient rel %.3e cosine %.7f" % (lc, lf, abs(lc - lf) / lf, rel(gc, gf), float(F.cosine_similarity(gc, gf, 0))))
    with torch.no_grad():
        h = L.forward_hidden(model, ids)
        rows = F.cross_entropy(model.logit_softcap(model.lm_head(h[0, :-1]).float()), ids[0, 1:], reduction="none")
        mom = torch.stack([rows[a:a + 64].mean() for a in range(0, 255, 64)]).mean()
        short = rows[:-1].sum() / rows.shape[0]
    for nm, v in (("mean of chunk means", mom), ("last row dropped", short)):
        d = abs(float(v) - lf) / lf
        check("gap3 control (%s) is rejected" % nm, d > 1e-5, "rel %.2e" % d)


def routes(path, idsf):
    model, params = G.setup(path)
    G.lora_init(params, 3)
    ids = G.real_ids(idsf, 64)
    Router = type(model.model.layers[0].mlp.gate)
    original = Router.forward
    log, on = [], [False]

    def rec(self, hidden_states):
        logits, w, idx = original(self, hidden_states)
        if on[0]:
            log.append(idx.detach().reshape(-1, idx.shape[-1]).sort(-1).values.cpu())
        return logits, w, idx
    Router.forward = rec

    def run():
        log.clear(); on[0] = True
        loss = L.chunked_loss(model, L.forward_hidden(model, ids), ids)
        on[0] = False
        for p in params:
            p.grad = None
        loss.backward()
        return float(loss), [r.clone() for r in log], torch.cat([p.grad.detach().float().reshape(-1) for p in params]).cpu()

    def setdiff(A, B):
        rows = diff = 0
        for a, b in zip(A, B):
            assert a.shape == b.shape
            inb = (a[:, :, None] == b[:, None, :]).any(-1)
            missing = (~inb).sum(-1)
            rows += a.shape[0]; diff += int((missing > 0).sum())
        return rows, diff, sum(float((~((a[:, :, None] == b[:, None, :]).any(-1))).sum()) for a, b in zip(A, B))
    l1, r1, g1 = run()
    l2, r2, g2 = run()
    model.float(); torch.cuda.empty_cache()
    lf, rf, gf = run()
    Router.forward = original
    k = r1[0].shape[1]
    n, d, m = setdiff(r1, r2)
    print("bf16 repeat: losses equal %s, router calls %d, rows with a different set %d of %d (zero control)" % (l1 == l2, len(r1), d, n))
    n, d, m = setdiff(r1, rf)
    print("bf16 vs FP32 free routing (64 tokens, forward only, sets): rows with a different top-%d set %d of %d (%.2f%%), mean set difference per row %.4f of %d" % (k, d, n, 100 * d / n, m / n, k))
    print("loss bf16 %.6f FP32 %.6f; gradient rel %.4f cosine %.6f" % (l1, lf, rel(g1, gf), float(F.cosine_similarity(g1, gf, 0))))
    print("ROUTES measurement done")


def causal(path, idsf):
    model, params = G.setup(path)
    G.lora_init(params, 4)
    ids = G.real_ids(idsf, 1536)
    for i in (256, 1100, 1532):
        try:
            torch.cuda.empty_cache()
            emb = model.model.embed_tokens(ids).detach().requires_grad_(True)
            h = model.model(inputs_embeds=emb, use_cache=False).last_hidden_state
            g = torch.Generator("cuda").manual_seed(i)
            (h[0, :i].float() * torch.randn(i, h.shape[-1], device="cuda", generator=g)).sum().backward()
            leak, used = float(emb.grad[0, i:].float().abs().max()), float(emb.grad[0, :i].float().abs().max())
            check("gap8 causality 1,536 tokens i=%d" % i, leak == 0.0 and used > 0.0, "later-position gradient max %g, earlier %g" % (leak, used))
        except torch.cuda.OutOfMemoryError as e:
            print("CANNOT RUN i=%d: CUDA OOM %s" % (i, str(e)[:120])); G.FAILS.append("oom")
            return


# ---- v2 (after the v1 FAIL, see gaps2_contract.json amendment_v2) -------------------------------------------------

def tiny64():
    """gap4 v2: FP64 copies of the captured modules, eps 1e-4 and 1e-5, fresh seed."""
    torch.use_deterministic_algorithms(True)
    torch.set_num_threads(4)
    torch.manual_seed(20261205)
    config, ref, pk = G.build_tiny(G.CFG_BANK)
    ref.eval()
    TYPES = ("Inkling2LoopShortConvolution", "Inkling2LoopDynamicShortConvolution", "Inkling2LoopMessageGate",
             "Inkling2LoopMessageAttentionResidual", "Inkling2LoopBlockAttentionResidual", "Inkling2LoopGatedOutputProjection",
             "Inkling2LoopSoftcappedSwiGLU")
    ids = torch.randint(0, 250, (1, 24), generator=torch.Generator().manual_seed(10))
    cap, seen, hs = [], set(), []
    for name, mod in ref.named_modules():
        pos = (type(mod).__name__, re.sub(r"\.layers\.\d+\.", ".layers.N.", name))
        if pos[0] in TYPES and pos not in seen:
            seen.add(pos)

            def pre(m, args, kwargs, name=name, pos=pos):
                if not any(torch.is_tensor(a) and a.numel() == 0 for a in args) and not any(c[0] == name for c in cap):
                    cap.append((name, m, tuple(a.detach().clone() if torch.is_tensor(a) else a for a in args),
                                {k: (v.detach().clone() if torch.is_tensor(v) else v) for k, v in kwargs.items()}))
            hs.append(mod.register_forward_pre_hook(pre, with_kwargs=True))
    with torch.no_grad():
        L.forward_hidden(ref, ids)
    for h in hs:
        h.remove()
    ref.double()
    gen = torch.Generator().manual_seed(124)

    def dbl(x):
        return x.double() if torch.is_tensor(x) and x.is_floating_point() else x
    cap = [(n, m, tuple(dbl(a) for a in args), {k: dbl(v) for k, v in kw.items()}) for n, m, args, kw in cap]
    tested, bad, ctl = 0, [], 0
    for name, mod, args, kwargs in cap:
        slots = [("arg%d" % i, i, None) for i, a in enumerate(args) if torch.is_tensor(a) and a.is_floating_point()] + \
                [(k, None, k) for k, v in kwargs.items() if torch.is_tensor(v) and v.is_floating_point()]
        for slot in slots:
            x0 = (args[slot[1]] if slot[1] is not None else kwargs[slot[2]]).clone()

            def call(x):
                a, kw = list(args), dict(kwargs)
                if slot[1] is not None:
                    a[slot[1]] = x
                else:
                    kw[slot[2]] = x
                o = mod(*a, **kw)
                return [t for t in (o if isinstance(o, tuple) else (o,)) if torch.is_tensor(t) and t.is_floating_point()]
            with torch.no_grad():
                cots = [torch.randn(o.shape, generator=gen, dtype=torch.float64) for o in call(x0)]

            def scalar(x):
                return sum((o * c).sum() for o, c in zip(call(x), cots))
            x = x0.clone().requires_grad_(True)
            s = scalar(x)
            if not s.requires_grad:
                continue
            (g,) = torch.autograd.grad(s, x)
            xc = x0.clone().requires_grad_(True)
            (gc,) = torch.autograd.grad(scalar(0.9 * xc.detach() + 0.1 * xc), xc)
            v = torch.randn(x0.shape, generator=gen, dtype=torch.float64) * (x0.abs().mean() + 1e-3)
            an, anc = float((g * v).sum()), float((gc * v).sum())
            if abs(an) <= 1e-6:
                print("  %-56s %s: analytic %.1e, NOT TESTED" % (name, slot[0], an)); continue
            rs = []
            for eps in (1e-4, 1e-5):
                with torch.no_grad():
                    rs.append(float((scalar(x0 + eps * v) - scalar(x0 - eps * v)) / (2 * eps)) / an)
            ok = all(0.97 <= r <= 1.03 for r in rs)
            tested += 1
            if not ok:
                bad.append((name, slot[0], rs))
            ctl += not all(0.97 <= r * an / anc <= 1.03 for r in rs) if anc else 1
            print("  %-56s %s: analytic %.4e ratios 1e-4 %.5f, 1e-5 %.5f%s" % (name, slot[0], an, rs[0], rs[1], "" if ok else "  <-- FAIL"), flush=True)
    check("gap4 v2 per-operator input gradients (FP64)", not bad, "%d tested, failing %s" % (tested, bad[:3]))
    check("gap4 v2 control rejected everywhere", ctl == tested and tested > 0, "%d of %d" % (ctl, tested))


def ce32(path, idsf):
    model, params = G.setup(path)
    G.lora_init(params, 5)
    ids = G.real_ids(idsf, 576)[:, 512:576]
    model.float(); torch.cuda.empty_cache()

    def lora(fn):
        for p in params:
            p.grad = None
        loss = fn(); loss.backward()
        return float(loss), torch.cat([p.grad.float().reshape(-1) for p in params]).cpu()
    full = lambda: F.cross_entropy(model.logit_softcap(model.lm_head(L.forward_hidden(model, ids)[0, :-1]).float()), ids[0, 1:])
    lf, gf = lora(full)
    for chunk in (16, 24):
        lc, gc = lora(lambda: L.chunked_loss(model, L.forward_hidden(model, ids), ids, chunk=chunk))
        check("gap3 v2 FP32 chunk %d vs full" % chunk, abs(lc - lf) / lf <= 1e-5 and rel(gc, gf) <= 1e-3 and float(F.cosine_similarity(gc, gf, 0)) >= 0.9999,
              "loss rel %.2e, gradient rel %.3e, cosine %.7f" % (abs(lc - lf) / lf, rel(gc, gf), float(F.cosine_similarity(gc, gf, 0))))
    with torch.no_grad():
        h = L.forward_hidden(model, ids)
        rows = F.cross_entropy(model.logit_softcap(model.lm_head(h[0, :-1]).float()), ids[0, 1:], reduction="none")
    for nm, v in (("mean of chunk means", torch.stack([rows[a:a + 24].mean() for a in range(0, 63, 24)]).mean()), ("last row dropped", rows[:-1].sum() / rows.shape[0])):
        check("gap3 v2 control (%s) rejected" % nm, abs(float(v) - lf) / lf > 1e-5, "rel %.2e" % (abs(float(v) - lf) / lf))


if __name__ == "__main__":
    mode = sys.argv[1]
    {"tiny": tiny, "tiny64": tiny64, "ce32": lambda: ce32(*sys.argv[2:4]), "fullce": lambda: fullce(*sys.argv[2:4]), "routes": lambda: routes(*sys.argv[2:4]), "causal": lambda: causal(*sys.argv[2:4])}[mode]()
    print("RESULT", "FAIL %s" % G.FAILS if G.FAILS else ("MEASURED" if mode == "routes" else "PASS"))
    sys.exit(1 if G.FAILS else 0)

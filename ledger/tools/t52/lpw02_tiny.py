#!/usr/bin/env python3
"""T52 LPW02 layer 1/2 checks on a tiny random inkling2_loop, FP32, CPU (no GPU). usage: lpw02_tiny.py
Thresholds (fixed before the first run of this script, v3.0.60):
  packed experts vs transformers' own dense experts, whole model: loss rel <= 1e-5, every LoRA grad rel <= 1e-4
  gradient checkpointing on/off and chunked/full CE: LoRA grad rel <= 1e-5
  causality: the gradient of hidden[:, :i] to inputs_embeds[:, i:] is EXACTLY zero
  finite-difference directional derivative, routing frozen at the analytic point (the fixed-routing rule of LPW section
  8.3): ratio at eps 1e-3 within [0.99, 1.01]. HISTORY: the first run (2026-12-01) used free routing with
  eps 1e-2 / 1e-3 and a gate of [0.97, 1.03]; it FAILED with 0.935 and 1.748. Cause checked: 80-913 of 4800 routing
  entries flip inside +/- eps (the loss is discontinuous); with the indices frozen the ratio converges to 1
  (0.9089 / 0.9916 / 0.9993 at 1e-2 / 3e-3 / 1e-3).
  training: 30 AdamW steps on one batch reduce the loss; base weights byte-identical afterwards; LoRA count right
  passes 1, 2, 3 run and share the same LoRA parameters; save / reload gives identical loss (fp32)
"""
import copy
import sys

import torch
import torch.nn.functional as F

import lpw_model as L
from transformers.models.inkling2_loop.configuration_inkling2_loop import Inkling2LoopTextConfig
from transformers.models.inkling2_loop.modeling_inkling2_loop import Inkling2LoopForCausalLM

torch.manual_seed(7)
CFG = dict(vocab_size=256, unpadded_vocab_size=250, hidden_size=64, num_hidden_layers=18, num_attention_heads=4,
           num_key_value_heads=2, head_dim=16, swa_num_attention_heads=4, swa_num_key_value_heads=2, swa_head_dim=16,
           sliding_window_size=64, d_rel=8, rel_extent=64, moe_intermediate_size=32, n_routed_experts=8,
           num_experts_per_tok=2, loop_layer_index_start=6, loop_layer_index_end=12, loop_num_passes=3,
           loop_gate_rank=8, n_layers_per_attn_res_block=6, pad_token_id=None, eos_token_id=0)
FAIL = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name, detail)
    if not ok:
        FAIL.append(name)


def rel(a, b):
    return float((a - b).norm() / (b.norm() + 1e-30))


def stack_parts(E, N, K, kind, g):
    """Random packed parts of one stack with N rows and K columns (as in the checkpoint: rows x K / 2 bytes)."""
    if kind == "nvfp4":
        codes = torch.randint(0, 256, (E, N, K // 2), dtype=torch.uint8, generator=g)
        scales = (torch.rand(E, N, K // 16, generator=g) * 0.2 + 0.05).to(torch.float8_e4m3fn).view(torch.uint8)
        return {"weight": codes, "weight_scale": scales, "weight_amax": torch.rand(E, generator=g) + 0.5,
                "weight_outer_scale_denominator": torch.tensor([4.0])}
    codes = (torch.randn(E, N, K, generator=g) * 0.5).clamp(-1.5, 1.5).to(torch.float8_e4m3fn).view(torch.uint8)
    scales = torch.randint(124, 130, (E, N, K // 32), dtype=torch.uint8, generator=g)
    return {"weight": codes, "weight_scale": scales}


def build():
    g = torch.Generator().manual_seed(11)
    config = Inkling2LoopTextConfig(**CFG)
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


def lora(model, params_from=None):
    ps = L.attach_lora(model)
    with torch.no_grad():
        for p in ps:
            if p.shape[0] != 8:  # B (out x r) is not r x in: give it a nonzero start so A has a gradient
                p.normal_(0, 0.01)
    return ps


def set_ckpt(model, on):
    model.train()
    if on:
        model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
    else:
        model.gradient_checkpointing_disable()


def run(model, ids, chunk=256):
    for p in model.parameters():
        p.grad = None
    loss = L.chunked_loss(model, L.forward_hidden(model, ids), ids, chunk)
    loss.backward()
    return loss, [p.grad.clone() for p in model.parameters() if p.requires_grad]


config, ref, pk = build()
for m in (ref, pk):
    for p in m.parameters():
        p.requires_grad_(False)
rp, pp = lora(ref), lora(pk)
with torch.no_grad():
    for a, b in zip(rp, pp):
        b.copy_(a)
ids = torch.randint(0, 250, (1, 40))
check("lora count", sum(p.numel() for p in pp) == 6 * 2 * 8 * (64 + 64), "params %d" % sum(p.numel() for p in pp))
calls = []
experts8 = pk.model.layers[8].mlp.experts  # a core layer, visited 3 times; hooks would miss the recompute (HF wraps forward)
run8 = experts8.run
experts8.run = lambda *a: (calls.append(1), run8(*a))[1]
set_ckpt(pk, True)
run(pk, ids)
on_calls = len(calls); calls.clear()
set_ckpt(pk, False)
run(pk, ids)
off_calls = len(calls); del experts8.run
check("checkpointing really recomputes", on_calls == 2 * off_calls and off_calls == 3, "expert calls in layer 8: %d with, %d without" % (on_calls, off_calls))

# whole model: packed experts against transformers' dense experts, same LoRA
set_ckpt(ref, False); set_ckpt(pk, False)
l0, g0 = run(ref, ids)
l1, g1 = run(pk, ids)
TOK = CFG["num_experts_per_tok"]
route_log = []


def count_flips(model_a, model_b):
    return sum(int((a != b).sum()) for a, b in zip(model_a, model_b))


check("loss packed vs transformers", rel(l1.detach(), l0.detach()) <= 1e-5, "rel %.2e" % rel(l1.detach(), l0.detach()))
gr = [rel(a, b) for a, b in zip(g1, g0)]
check("every LoRA grad packed vs transformers", max(gr) <= 1e-4, "max rel %.2e" % max(gr))

# checkpointing and chunked CE
set_ckpt(pk, True)
l2, g2 = run(pk, ids)
check("checkpointing on vs off", max(rel(a, b) for a, b in zip(g2, g1)) <= 1e-5,
      "max rel %.2e" % max(rel(a, b) for a, b in zip(g2, g1)))
set_ckpt(pk, True)
l3, g3 = run(pk, ids, chunk=7)
check("chunked CE vs full", max(rel(a, b) for a, b in zip(g3, g2)) <= 1e-5 and rel(l3.detach(), l2.detach()) <= 1e-6,
      "grad max rel %.2e" % max(rel(a, b) for a, b in zip(g3, g2)))

# causality by gradient: exactly zero where the mask forbids information flow
set_ckpt(pk, False)
emb = pk.model.embed_tokens(ids).detach().requires_grad_(True)
for i in (5, 17, 33):
    if emb.grad is not None:
        emb.grad = None
    h = pk.model(inputs_embeds=emb, use_cache=False).last_hidden_state
    (h[0, :i] * torch.randn(i, h.shape[-1])).sum().backward()
    leak = float(emb.grad[0, i:].abs().max())
    used = float(emb.grad[0, :i].abs().max())
    check("causality i=%d" % i, leak == 0.0 and used > 0.0, "max |grad| at later positions %g, earlier %g" % (leak, used))

# finite differences
set_ckpt(pk, False)
_, grads = run(pk, ids)
tot = torch.sqrt(sum((g * g).sum() for g in grads))
for eps in (1e-2, 1e-3):
    with torch.no_grad():
        for p, g in zip(pp, grads):
            p.add_(g / tot, alpha=eps)
    lp = L.chunked_loss(pk, L.forward_hidden(pk, ids), ids).item()
    with torch.no_grad():
        for p, g in zip(pp, grads):
            p.sub_(g / tot, alpha=2 * eps)
    lm = L.chunked_loss(pk, L.forward_hidden(pk, ids), ids).item()
    with torch.no_grad():
        for p, g in zip(pp, grads):
            p.add_(g / tot, alpha=eps)
    ratio = (lp - lm) / (2 * eps) / float(tot)
    print("INFO  directional derivative, free routing, eps %g (first-run gate [0.97, 1.03] FAILED; see docstring): ratio %.5f"
          % (eps, ratio))

# diagnostic (not a gate): does the FD fail because top-k routing flips inside +/- eps?
router_cls = type(pk.model.layers[0].mlp.gate)
orig_router = router_cls.forward
frozen = {}


def recording(self, hidden_states):
    out = orig_router(self, hidden_states)
    frozen.setdefault(id(self), []).append(out[2].detach().clone())
    return out


router_cls.forward = recording


def routing_for(model, ids_):
    frozen.clear()
    with torch.no_grad():
        L.forward_hidden(model, ids_)
    return {k: [x.clone() for x in v] for k, v in frozen.items()}


base_routes = routing_for(pk, ids)


def flips_at(eps):
    with torch.no_grad():
        for p, g in zip(pp, grads):
            p.add_(g / tot, alpha=eps)
    r = routing_for(pk, ids)
    with torch.no_grad():
        for p, g in zip(pp, grads):
            p.sub_(g / tot, alpha=eps)
    return sum(int((a != b).sum()) for k in base_routes for a, b in zip(base_routes[k], r.get(k, [])))


def loss_with(eps, routes=None):
    it = {k: iter(v) for k, v in (routes or {}).items()}

    def fixed(self, hidden_states):
        logits, _, _ = orig_router(self, hidden_states)
        scores = self.score_fn(logits)
        idx = next(it[id(self)])
        weights = scores.gather(1, idx)
        weights = weights / (weights.sum(dim=-1, keepdim=True) + 1e-20)
        return logits, weights * self.routed_scaling_factor, idx
    with torch.no_grad():
        for p, g in zip(pp, grads):
            p.add_(g / tot, alpha=eps)
    router_cls.forward = fixed if routes else orig_router
    with torch.no_grad():
        out = L.chunked_loss(pk, L.forward_hidden(pk, ids), ids).item()
    router_cls.forward = recording
    with torch.no_grad():
        for p, g in zip(pp, grads):
            p.sub_(g / tot, alpha=eps)
    return out


gate_ratio = (loss_with(1e-3, base_routes) - loss_with(-1e-3, base_routes)) / 2e-3 / float(tot)
check("directional derivative (frozen routing, eps 1e-3)", 0.99 <= gate_ratio <= 1.01, "ratio %.5f" % gate_ratio)
for eps in (1e-1, 3e-2, 1e-2, 3e-3, 1e-3):
    fl = flips_at(eps) + flips_at(-eps)
    free = (loss_with(eps) - loss_with(-eps)) / (2 * eps) / float(tot)
    fix = (loss_with(eps, base_routes) - loss_with(-eps, base_routes)) / (2 * eps) / float(tot)
    print("DIAG eps %g routing entries changed %d of %d: free-route ratio %.4f, frozen-route ratio %.4f"
          % (eps, fl, 2 * sum(x.numel() for v in base_routes.values() for x in v), free, fix))
router_cls.forward = orig_router
print("DIAG |grad| %.5f" % float(tot))

# passes
for n in (1, 2, 3):
    pk.config.loop_num_passes = n
    loss, gs = run(pk, ids)
    check("passes %d" % n, torch.isfinite(loss) and all(torch.isfinite(g).all() for g in gs), "loss %.5f" % float(loss))
pk.config.loop_num_passes = 3

# training: base bytes unchanged, loss falls, save / reload
base_before = {n: p.detach().clone() for n, p in pk.named_parameters() if not p.requires_grad}
buf_before = {n: b.detach().clone() for n, b in pk.named_buffers()}
opt = torch.optim.AdamW(pp, lr=1e-2, betas=(0.9, 0.95), weight_decay=0.0)
first = None
for step in range(30):
    loss, _ = run(pk, ids)
    first = float(loss) if first is None else first
    torch.nn.utils.clip_grad_norm_(pp, 1.0)
    opt.step(); opt.zero_grad()
loss_end = float(run(pk, ids)[0])
check("30 AdamW steps lower the loss", loss_end < first, "%.5f -> %.5f" % (first, loss_end))
check("base parameters byte-identical", all(torch.equal(v, dict(pk.named_parameters())[n]) for n, v in base_before.items())
      and all(torch.equal(v, dict(pk.named_buffers())[n]) for n, v in buf_before.items()))
saved = {n: p.detach().clone() for n, p in pk.named_parameters() if p.requires_grad}
before = float(run(pk, ids)[0])
with torch.no_grad():
    for p in pp:
        p.mul_(0.5)
changed = float(run(pk, ids)[0])
with torch.no_grad():
    for n, p in pk.named_parameters():
        if p.requires_grad:
            p.copy_(saved[n])
again = float(run(pk, ids)[0])
check("save / reload: same loss after reload, and scaling the LoRA does change it", again == before and changed != before,
      "%.6f %.6f %.6f" % (before, changed, again))
print("TINY", "PASS" if not FAIL else "FAIL %s" % FAIL)
sys.exit(1 if FAIL else 0)

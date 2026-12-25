#!/usr/bin/env python3
"""G3-1/G3a/G3b: Gradient/resume gates and R3->R2 distillation training on B.

Modes:
  --mode gate   : Run zero-init, R1 zero-grad, R2 finite-diff, frozen SHA-256,
                  resume equivalence, and timing/VRAM probes.
  --mode train  : Train one distillation arm, evaluating formal_dev.jsonl
                  at R2 periodically and best checkpoint at R2/R3 (+ R1 check).
"""
import argparse
import gc
import gzip
import hashlib
import json
import math
import pathlib
import random
import statistics
import sys
import time

import tokenizers
import torch
import torch.nn as nn
import torch.nn.functional as F
from safetensors.torch import save_file
from transformers.models.inkling2_loop import modeling_inkling2_loop as M_mod

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import lpw_model as L

EXPECTED_SHARD_SIZE = 19526019168
CORE_LAYERS = list(range(6, 18))
PORTS = ("q", "k", "v", "mlp")
PROJS = ("down_proj", "forget_gate_proj", "message_gate_proj")


def fast_verify_model_dir(root: pathlib.Path, pin: dict):
    shard = root / "model-00001-of-00001.safetensors"
    assert shard.is_file() and shard.stat().st_size == EXPECTED_SHARD_SIZE
    for name in ("config.json", "tokenizer.json"):
        p = root / name
        meta = pin["files"][name]
        assert p.stat().st_size == meta["bytes"]
        if meta.get("lfs_sha256"):
            h = hashlib.sha256(p.read_bytes()).hexdigest()
            assert h == meta["lfs_sha256"], f"{name} lfs sha mismatch"
        else:
            h = hashlib.sha1(f"blob {meta['bytes']}\0".encode() + p.read_bytes()).hexdigest()
            assert h == meta["oid"], f"{name} oid mismatch"


def tensor_sha256(t: torch.Tensor) -> str:
    b = t.detach().cpu().contiguous().view(torch.uint8).numpy().tobytes()
    return hashlib.sha256(b).hexdigest()


class DeltaLinear(nn.Module):
    """Frozen linear + FP32 zero-init additive delta; exposes .weight for dtype queries."""

    def __init__(self, base: nn.Linear):
        super().__init__()
        self.base = base
        self.base.weight.requires_grad_(False)
        if self.base.bias is not None:
            self.base.bias.requires_grad_(False)
        self.delta = nn.Parameter(
            torch.zeros(base.weight.shape, device=base.weight.device, dtype=torch.float32)
        )

    @property
    def weight(self):
        return self.base.weight

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        y = self.base(x)
        return y + F.linear(x.float(), self.delta).to(y.dtype)


def attach_delta_message_input(model):
    mi = model.model.message_input
    mi.query.requires_grad_(False)
    mi.delta_query = nn.Parameter(
        torch.zeros(mi.query.shape, device=mi.query.device, dtype=torch.float32)
    )

    def patched_forward(block_states: torch.Tensor, partial_block_states: torch.Tensor, loop_layer_idx: int) -> torch.Tensor:
        stacked_states = torch.cat([block_states, partial_block_states.unsqueeze(-2)], dim=-2).float()
        stacked_states = mi.norm(stacked_states)
        hidden_size = stacked_states.shape[-1]
        query_states = (mi.query + mi.delta_query)[loop_layer_idx].float()
        query_states = query_states.expand(*stacked_states.shape[:-2], -1, -1)
        attn_iface = M_mod.ALL_ATTENTION_FUNCTIONS.get_interface(
            mi.config._attn_implementation, M_mod.eager_attention_forward
        )
        attn_output, _ = attn_iface(
            mi, query_states, stacked_states, stacked_states, None, scaling=hidden_size**-0.5
        )
        return attn_output.transpose(1, 2)

    mi.forward = patched_forward
    return "model.message_input.delta_query", mi.delta_query


def attach_scope(model, scope: str):
    """Attach trainable wrappers for scope; returns (named_params_dict, param_groups_info)."""
    named = {}
    if scope == "l06_v_forget":
        gate = model.model.layers[6].v_message_gate
        gate.forget_gate_proj = DeltaLinear(gate.forget_gate_proj)
        named["model.layers.6.v_message_gate.forget_gate_proj.delta"] = gate.forget_gate_proj.delta
    elif scope in ("ctrl_all", "ctrl_all_lora"):
        for i in CORE_LAYERS:
            lyr = model.model.layers[i]
            for p in PORTS:
                gate = getattr(lyr, p + "_message_gate")
                for proj in PROJS:
                    wrapped = DeltaLinear(getattr(gate, proj))
                    setattr(gate, proj, wrapped)
                    named[f"model.layers.{i}.{p}_message_gate.{proj}.delta"] = wrapped.delta
        qname, qparam = attach_delta_message_input(model)
        named[qname] = qparam
        if scope == "ctrl_all_lora":
            L.attach_lora(model, r=8, alpha=16)
            for i in CORE_LAYERS:
                attn = model.model.layers[i].self_attn
                for holder_name in ("q_proj", "o_proj"):
                    lora_mod = getattr(attn, holder_name).linear
                    named[f"model.layers.{i}.self_attn.{holder_name}.linear.A"] = lora_mod.A
                    named[f"model.layers.{i}.self_attn.{holder_name}.linear.B"] = lora_mod.B
    else:
        raise ValueError(f"Unknown scope: {scope}")
    return named


def build_optimizer(named_params: dict, scope: str, lr: float):
    if scope == "l06_v_forget":
        groups = [{"params": list(named_params.values()), "lr": lr, "base_lr": lr, "name": "all"}]
    else:
        down_ps = [p for k, p in named_params.items() if ".down_proj.delta" in k]
        other_ps = [p for k, p in named_params.items() if ".down_proj.delta" not in k]
        groups = [
            {"params": down_ps, "lr": lr * 0.33, "base_lr": lr * 0.33, "name": "down_proj"},
            {"params": other_ps, "lr": lr, "base_lr": lr, "name": "other"},
        ]
    opt = torch.optim.AdamW(groups, betas=(0.9, 0.95), weight_decay=0.0)
    return opt


def set_lr(opt, step_1idx: int, total_steps: int, warmup_steps: int = 2, min_ratio: float = 0.2):
    if step_1idx <= warmup_steps:
        mult = step_1idx / max(1, warmup_steps)
    else:
        prog = (step_1idx - warmup_steps) / max(1, total_steps - warmup_steps)
        prog = min(1.0, max(0.0, prog))
        mult = min_ratio + 0.5 * (1.0 - min_ratio) * (1.0 + math.cos(math.pi * prog))
    for g in opt.param_groups:
        g["lr"] = g["base_lr"] * mult
    return mult


def load_dataset(root: pathlib.Path, tok, filename: str):
    items = [json.loads(line) for line in (root / filename).read_text().splitlines() if line.strip()]
    enc = lambda s: tok.encode(s, add_special_tokens=False).ids
    for it in items:
        a, b = enc(it["prefix"]), enc(it["target"])
        assert a and b and a + b == enc(it["prefix"] + it["target"]), f"merge on {it['case_id']}"
        assert len(b) == 1, f"expected single-token target on {it['case_id']}, got {len(b)}"
        it["_a"], it["_b"] = a, b
    return items


def load_teachers(root: pathlib.Path, filename: str):
    p = root / filename
    raw = p.read_bytes()
    exp = (root / (filename + ".sha256")).read_text().strip()
    assert hashlib.sha256(raw).hexdigest() == exp, "teacher SHA mismatch"
    d = json.loads(gzip.decompress(raw))
    by_id = {r["case_id"]: r for r in d["rows"]}
    return d, by_id


def compute_loss_batch(model, chunk, teacher_by_id, objective: str):
    seqs = [it["_a"] + it["_b"] for it in chunk]
    max_len = max(len(s) for s in seqs)
    x = torch.zeros((len(chunk), max_len), device="cuda", dtype=torch.long)
    am = torch.zeros((len(chunk), max_len), device="cuda", dtype=torch.long)
    for j, s in enumerate(seqs):
        x[j, : len(s)] = torch.tensor(s, device="cuda", dtype=torch.long)
        am[j, : len(s)] = 1
    h = model.model(input_ids=x, attention_mask=am, use_cache=False).last_hidden_state
    losses = []
    for j, it in enumerate(chunk):
        la = len(it["_a"])
        logits = model.logit_softcap(model.lm_head(h[j, la - 1]).float())
        tr = teacher_by_id[it["case_id"]]
        if objective == "c22_hard":
            tgt = torch.tensor(tr["R2"]["top1_id"], device="cuda", dtype=torch.long)
            losses.append(F.cross_entropy(logits, tgt))
        elif objective == "c32_hard":
            tgt = torch.tensor(tr["R3"]["top1_id"], device="cuda", dtype=torch.long)
            losses.append(F.cross_entropy(logits, tgt))
        elif objective == "gt_ref":
            tgt = torch.tensor(it["_b"][0], device="cuda", dtype=torch.long)
            losses.append(F.cross_entropy(logits, tgt))
        elif objective == "c32_kl":
            log_q = F.log_softmax(logits, dim=-1)
            idx3 = torch.tensor(tr["R3"]["top64_ids"], device="cuda", dtype=torch.long)
            l3 = torch.tensor(tr["R3"]["top64_lps"], device="cuda", dtype=torch.float32)
            p = F.softmax(l3, dim=-1)
            kl = (p * (torch.log(p.clamp_min(1e-12)) - log_q[idx3])).sum()
            losses.append(kl)
        else:
            raise ValueError(f"Unknown objective: {objective}")
    return torch.stack(losses).mean()


def eval_dev(model, items, batch_size=16, return_logits=False):
    nlls, exacts, logits_list = [], [], []
    with torch.no_grad():
        for s_idx in range(0, len(items), batch_size):
            chunk = items[s_idx : s_idx + batch_size]
            seqs = [it["_a"] + it["_b"] for it in chunk]
            max_len = max(len(s) for s in seqs)
            x = torch.zeros((len(chunk), max_len), device="cuda", dtype=torch.long)
            am = torch.zeros((len(chunk), max_len), device="cuda", dtype=torch.long)
            for j, s in enumerate(seqs):
                x[j, : len(s)] = torch.tensor(s, device="cuda", dtype=torch.long)
                am[j, : len(s)] = 1
            h = model.model(input_ids=x, attention_mask=am, use_cache=False).last_hidden_state
            for j, it in enumerate(chunk):
                la = len(it["_a"])
                gt_id = it["_b"][0]
                logits = model.logit_softcap(model.lm_head(h[j, la - 1]).float())
                lps = F.log_softmax(logits, dim=-1)
                nlls.append(float((-lps[gt_id]).item()))
                exacts.append(int(logits.argmax(-1).item()) == gt_id)
                if return_logits:
                    logits_list.append(logits.cpu())
    by_fam = {}
    for it, nll, ex in zip(items, nlls, exacts):
        by_fam.setdefault(it["family"], []).append((nll, ex))
    fam_summary = {
        f: dict(mean_nll=statistics.mean(x[0] for x in vs), acc=statistics.mean(x[1] for x in vs))
        for f, vs in sorted(by_fam.items())
    }
    return dict(
        mean_nll=statistics.mean(nlls),
        acc=statistics.mean(exacts),
        by_family=fam_summary,
        nlls=nlls,
        exacts=exacts,
        logits=logits_list if return_logits else None,
    )


def snapshot_frozen_hashes(model):
    h = {}
    h["embed_tokens"] = tensor_sha256(model.model.embed_tokens.weight)
    h["lm_head"] = tensor_sha256(model.lm_head.weight)
    fg = model.model.layers[6].v_message_gate.forget_gate_proj
    h["L6_v_forget_base"] = tensor_sha256(fg.base.weight if isinstance(fg, DeltaLinear) else fg.weight)
    qp = model.model.layers[6].self_attn.q_proj.linear
    h["L6_q_proj_base"] = tensor_sha256(qp.base.weight if hasattr(qp, "base") else qp.weight)
    for li in (6, 17):
        ex = model.model.layers[li].mlp.experts
        for stack in ("w13", "w2"):
            ew = getattr(ex, stack)
            h[f"L{li}_{stack}_codes"] = tensor_sha256(ew.codes)
            h[f"L{li}_{stack}_scales"] = tensor_sha256(ew.scales)
    return h


def delta_norms(named_params: dict):
    total_sq = 0.0
    max_abs = 0.0
    for p in named_params.values():
        total_sq += float(p.detach().float().pow(2).sum().item())
        max_abs = max(max_abs, float(p.detach().float().abs().max().item()))
    return dict(l2_norm=math.sqrt(total_sq), max_abs=max_abs)


def run_gate(root, args, pin, tok, train_items, dev_items, teacher_by_id):
    out_dir = root / args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    report = {}
    model_path = str(root / "models" / args.model)

    # 1. Zero-init identity check on l06_v_forget and ctrl_all_lora
    zres = {}
    for scope in ("l06_v_forget", "ctrl_all_lora"):
        m = L.load_text_model(model_path, passes=2).eval()
        ref = eval_dev(m, dev_items[:4], batch_size=4, return_logits=True)
        named = attach_scope(m, scope)
        got = eval_dev(m, dev_items[:4], batch_size=4, return_logits=True)
        max_diff = max(float((a - b).abs().max().item()) for a, b in zip(ref["logits"], got["logits"]))
        n_params = sum(p.numel() for p in named.values())
        zres[scope] = dict(max_abs_logits_diff=max_diff, trainable_params=n_params)
        print(f"GATE zero_init {scope}: max_abs_logits_diff={max_diff:.6g} params={n_params}", flush=True)
        assert max_diff == 0.0, f"zero_init failed for {scope}: {max_diff}"
        del m, named, ref, got
        gc.collect()
        torch.cuda.empty_cache()
    report["zero_init"] = zres

    # 2. R1 zero-gradient check on ctrl_all
    m = L.load_text_model(model_path, passes=1).eval()
    named = attach_scope(m, "ctrl_all")
    m.config.loop_num_passes = 1
    loss_r1 = compute_loss_batch(m, train_items[:2], teacher_by_id, "c32_kl")
    if not loss_r1.requires_grad:
        r1_ok = True
        r1_info = dict(requires_grad=False, nonzero_grads=0)
    else:
        loss_r1.backward()
        nz = sum(1 for p in named.values() if p.grad is not None and float(p.grad.abs().max().item()) > 0)
        r1_ok = (nz == 0)
        r1_info = dict(requires_grad=True, nonzero_grads=nz)
    print(f"GATE r1_zero_grad ctrl_all: ok={r1_ok} {r1_info}", flush=True)
    assert r1_ok, f"R1 leaked grad: {r1_info}"
    report["r1_zero_grad"] = r1_info
    del m, named, loss_r1
    gc.collect()
    torch.cuda.empty_cache()

    # 3. R2 gradient & central finite-difference check on l06_v_forget
    m = L.load_text_model(model_path, passes=2).eval()
    named = attach_scope(m, "l06_v_forget")
    delta_p = next(iter(named.values()))
    loss_r2 = compute_loss_batch(m, train_items[:2], teacher_by_id, "c32_kl")
    loss_r2.backward()
    g = delta_p.grad.detach().float().clone()
    gnorm = float(g.norm().item())
    assert math.isfinite(gnorm) and gnorm > 0.0, f"bad grad norm: {gnorm}"
    # Choose direction aligned with grad (normalized) and probe eps values to check sign vs BF16 MoE step noise
    v = g / (g.norm() + 1e-12)
    dir_deriv = float((g * v).sum().item())
    eps = 2e-3
    fd_probes = {}
    with torch.no_grad():
        for ep_v in (2e-3, 5e-2, 2e-1):
            delta_p.copy_(ep_v * v)
            lp = float(compute_loss_batch(m, train_items[:2], teacher_by_id, "c32_kl").item())
            delta_p.copy_(-ep_v * v)
            lm = float(compute_loss_batch(m, train_items[:2], teacher_by_id, "c32_kl").item())
            fd_probes[str(ep_v)] = dict(l_plus=lp, l_minus=lm, fd=(lp - lm) / (2.0 * ep_v))
        delta_p.zero_()
    fd = fd_probes[str(eps)]["fd"]
    rel_err = abs(fd - dir_deriv) / (abs(dir_deriv) + 1e-12)
    same_sign = (fd * dir_deriv) > 0
    print(f"GATE r2_grad_fd: grad_norm={gnorm:.6f} dir_deriv={dir_deriv:.6f} fd(2e-3)={fd:.6f} rel_err={rel_err:.4f} same_sign={same_sign} probes={fd_probes}", flush=True)
    assert math.isfinite(fd) and same_sign, f"Finite-diff failed: dir_deriv={dir_deriv} fd={fd}"
    report["r2_grad_fd"] = dict(grad_norm=gnorm, dir_deriv=dir_deriv, fd=fd, eps=eps, rel_err=rel_err, same_sign=same_sign, probes=fd_probes)
    del m, named, delta_p, loss_r2, g, v
    gc.collect()
    torch.cuda.empty_cache()

    # 4. Frozen base + packed expert SHA-256 invariance across 1 optimizer step on ctrl_all_lora
    m = L.load_text_model(model_path, passes=2).eval()
    named = attach_scope(m, "ctrl_all_lora")
    hashes_before = snapshot_frozen_hashes(m)
    opt = build_optimizer(named, "ctrl_all_lora", 3e-4)
    opt.zero_grad(set_to_none=True)
    loss_s = compute_loss_batch(m, train_items[:4], teacher_by_id, "c32_kl")
    loss_s.backward()
    torch.nn.utils.clip_grad_norm_(list(named.values()), 1.0)
    opt.step()
    hashes_after = snapshot_frozen_hashes(m)
    sha_ok = (hashes_before == hashes_after)
    print(f"GATE frozen_sha_invariant ctrl_all_lora: ok={sha_ok} ({len(hashes_before)} tensors)", flush=True)
    assert sha_ok, f"Frozen weights mutated! diff={[k for k in hashes_before if hashes_before[k]!=hashes_after[k]]}"
    report["frozen_sha_invariant"] = dict(ok=sha_ok, checked=list(hashes_before.keys()))
    del m, named, opt, loss_s
    gc.collect()
    torch.cuda.empty_cache()

    # 5. Resume equivalence check on l06_v_forget (continuous 2 updates vs save@1 + restore + update 2)
    def run_update(model, opt, items_slice):
        opt.zero_grad(set_to_none=True)
        l = compute_loss_batch(model, items_slice, teacher_by_id, "c32_kl")
        l.backward()
        torch.nn.utils.clip_grad_norm_(opt.param_groups[0]["params"], 1.0)
        opt.step()
        return float(l.item())

    torch.manual_seed(4090)
    torch.cuda.manual_seed_all(4090)
    m = L.load_text_model(model_path, passes=2).eval()
    named = attach_scope(m, "l06_v_forget")
    opt = build_optimizer(named, "l06_v_forget", 5e-4)
    run_update(m, opt, train_items[:4])
    opt_sd = opt.state_dict()
    ckpt = dict(
        named={k: v.detach().cpu().clone() for k, v in named.items()},
        opt={
            "state": {
                idx: {sk: (sv.detach().cpu().clone() if torch.is_tensor(sv) else sv) for sk, sv in sd.items()}
                for idx, sd in opt_sd["state"].items()
            },
            "param_groups": [dict(g) for g in opt_sd["param_groups"]],
        },
        cpu_rng=torch.get_rng_state(),
        cuda_rng=torch.cuda.get_rng_state_all(),
    )
    run_update(m, opt, train_items[4:8])
    cont_delta = {k: v.detach().cpu().clone() for k, v in named.items()}
    cont_eval = eval_dev(m, dev_items[:4], batch_size=4, return_logits=True)
    del m, named, opt
    gc.collect()
    torch.cuda.empty_cache()

    m2 = L.load_text_model(model_path, passes=2).eval()
    named2 = attach_scope(m2, "l06_v_forget")
    opt2 = build_optimizer(named2, "l06_v_forget", 5e-4)
    with torch.no_grad():
        for k, v in named2.items():
            v.copy_(ckpt["named"][k].to(v.device))
    opt2.load_state_dict(ckpt["opt"])
    torch.set_rng_state(ckpt["cpu_rng"])
    torch.cuda.set_rng_state_all(ckpt["cuda_rng"])
    run_update(m2, opt2, train_items[4:8])
    res_eval = eval_dev(m2, dev_items[:4], batch_size=4, return_logits=True)
    max_delta_diff = max(float((cont_delta[k] - v.detach().cpu()).abs().max().item()) for k, v in named2.items())
    max_log_diff = max(float((a - b).abs().max().item()) for a, b in zip(cont_eval["logits"], res_eval["logits"]))
    print(f"GATE resume_equiv: max_abs_delta_diff={max_delta_diff:.6g} max_abs_dev_logits_diff={max_log_diff:.6g}", flush=True)
    assert max_delta_diff == 0.0 and max_log_diff == 0.0, f"Resume mismatch: {max_delta_diff}, {max_log_diff}"
    report["resume_equiv"] = dict(max_abs_delta_diff=max_delta_diff, max_abs_dev_logits_diff=max_log_diff)
    del m2, named2, opt2, ckpt, cont_eval, res_eval, cont_delta
    gc.collect()
    torch.cuda.empty_cache()

    # 6. Timing & VRAM probe on ctrl_all_lora (microbatch=4, grad_accum=4)
    torch.cuda.reset_peak_memory_stats()
    m = L.load_text_model(model_path, passes=2).eval()
    named = attach_scope(m, "ctrl_all_lora")
    opt = build_optimizer(named, "ctrl_all_lora", 3e-4)
    mb, ga = args.microbatch, args.grad_accum
    step_times = []
    for u in range(2):
        torch.cuda.synchronize()
        ts = time.monotonic()
        opt.zero_grad(set_to_none=True)
        for j in range(ga):
            sl = train_items[(u * mb * ga + j * mb) : (u * mb * ga + (j + 1) * mb)]
            l = compute_loss_batch(m, sl, teacher_by_id, "c32_kl") / ga
            l.backward()
        torch.nn.utils.clip_grad_norm_(list(named.values()), 1.0)
        opt.step()
        torch.cuda.synchronize()
        step_times.append(time.monotonic() - ts)
    peak_gib = torch.cuda.max_memory_allocated() / 2**30
    sec_per_update = statistics.mean(step_times)
    proj_s = sec_per_update * (3 * 16 + 5 * 24)
    print(
        f"GATE timing_probe ctrl_all_lora (mb={mb}, ga={ga}): step_s={step_times} "
        f"mean={sec_per_update:.2f}s peak={peak_gib:.2f}GiB proj_168upd={proj_s/60:.1f}min",
        flush=True,
    )
    report["timing_probe"] = dict(
        scope="ctrl_all_lora",
        microbatch=mb,
        grad_accum=ga,
        step_times_s=step_times,
        sec_per_update=sec_per_update,
        peak_alloc_GiB=peak_gib,
        projected_168_updates_min=proj_s / 60.0,
    )
    (out_dir / "g3_gate_report.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    print("G3_GATE_ALL_PASS", flush=True)


def run_train(root, args, pin, tok, train_items, dev_items, teacher_meta, teacher_by_id):
    t0 = time.monotonic()
    out_dir = root / args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    torch.cuda.reset_peak_memory_stats()

    torch.manual_seed(args.seed)
    torch.cuda.manual_seed_all(args.seed)
    rng = random.Random(args.seed)

    model_path = str(root / "models" / args.model)
    m = L.load_text_model(model_path, passes=2).eval()
    named = attach_scope(m, args.scope)
    n_params = sum(p.numel() for p in named.values())
    opt = build_optimizer(named, args.scope, args.lr)

    # Step-0 baseline dev eval (R2)
    m.config.loop_num_passes = 2
    ev0 = eval_dev(m, dev_items, batch_size=16)
    print(
        f"[{args.name}] step=0 R2 dev_nll={ev0['mean_nll']:.4f} dev_acc={ev0['acc']:.3f} "
        f"scope={args.scope} obj={args.objective} params={n_params}",
        flush=True,
    )

    eff_bs = args.microbatch * args.grad_accum
    assert len(train_items) % eff_bs == 0, f"train size {len(train_items)} not divisible by eff_bs {eff_bs}"
    steps_per_epoch = len(train_items) // eff_bs
    total_steps = args.epochs * steps_per_epoch

    history = [dict(step=0, dev_r2_nll=ev0["mean_nll"], dev_r2_acc=ev0["acc"], dev_r2_by_family=ev0["by_family"])]
    best_nll = ev0["mean_nll"]
    best_step = 0
    best_state = {k: v.detach().cpu().clone() for k, v in named.items()}

    global_step = 0
    for ep in range(args.epochs):
        order = list(range(len(train_items)))
        rng.shuffle(order)
        for b_idx in range(steps_per_epoch):
            global_step += 1
            mult = set_lr(opt, global_step, total_steps, warmup_steps=2, min_ratio=0.2)
            opt.zero_grad(set_to_none=True)
            batch_idxs = order[b_idx * eff_bs : (b_idx + 1) * eff_bs]
            ts = time.monotonic()
            loss_sum = 0.0
            for j in range(args.grad_accum):
                sl_idxs = batch_idxs[j * args.microbatch : (j + 1) * args.microbatch]
                chunk = [train_items[i] for i in sl_idxs]
                l = compute_loss_batch(m, chunk, teacher_by_id, args.objective) / args.grad_accum
                l.backward()
                loss_sum += float(l.item())
            gnorm = float(torch.nn.utils.clip_grad_norm_(list(named.values()), 1.0).item())
            assert math.isfinite(loss_sum) and math.isfinite(gnorm), f"Non-finite at step {global_step}: loss={loss_sum} gnorm={gnorm}"
            opt.step()
            step_s = time.monotonic() - ts

            rec = dict(step=global_step, epoch=ep + 1, train_loss=loss_sum, grad_norm=gnorm, lr_mult=mult, step_s=step_s)
            if global_step % args.eval_every == 0 or global_step == total_steps:
                ev = eval_dev(m, dev_items, batch_size=16)
                dn = delta_norms(named)
                rec.update(
                    dev_r2_nll=ev["mean_nll"],
                    dev_r2_acc=ev["acc"],
                    dev_r2_by_family=ev["by_family"],
                    delta_l2=dn["l2_norm"],
                    delta_max_abs=dn["max_abs"],
                )
                print(
                    f"[{args.name}] step={global_step:2d}/{total_steps} loss={loss_sum:.4f} gnorm={gnorm:.3f} "
                    f"lr_m={mult:.2f} dev_nll={ev['mean_nll']:.4f} dev_acc={ev['acc']:.3f} "
                    f"dL2={dn['l2_norm']:.3f} step_s={step_s:.2f}",
                    flush=True,
                )
                if ev["mean_nll"] < best_nll:
                    best_nll = ev["mean_nll"]
                    best_step = global_step
                    best_state = {k: v.detach().cpu().clone() for k, v in named.items()}
            else:
                print(
                    f"[{args.name}] step={global_step:2d}/{total_steps} loss={loss_sum:.4f} gnorm={gnorm:.3f} "
                    f"lr_m={mult:.2f} step_s={step_s:.2f}",
                    flush=True,
                )
            history.append(rec)

    # Restore best checkpoint & run full dev evaluation at R2 and R3 (+ R1 untouched check on 8 items)
    with torch.no_grad():
        for k, v in named.items():
            v.copy_(best_state[k].to(v.device))
    m.config.loop_num_passes = 2
    best_r2 = eval_dev(m, dev_items, batch_size=16)
    m.config.loop_num_passes = 3
    best_r3 = eval_dev(m, dev_items, batch_size=16)
    m.config.loop_num_passes = 1
    best_r1 = eval_dev(m, dev_items[:8], batch_size=8)

    # Save best_delta.safetensors (+ .sha256)
    delta_path = out_dir / f"{args.name}_best_delta.safetensors"
    save_file(best_state, str(delta_path))
    delta_sha = hashlib.sha256(delta_path.read_bytes()).hexdigest()
    (out_dir / f"{args.name}_best_delta.safetensors.sha256").write_text(delta_sha + "\n")

    elapsed_s = time.monotonic() - t0
    peak = torch.cuda.max_memory_allocated()
    receipt = dict(
        name=args.name,
        model=args.model,
        revision=pin["revision"],
        scope=args.scope,
        objective=args.objective,
        trainable_params=n_params,
        epochs=args.epochs,
        total_steps=total_steps,
        lr=args.lr,
        microbatch=args.microbatch,
        grad_accum=args.grad_accum,
        seed=args.seed,
        lpw_chunk=L.CHUNK,
        teachers_data_sha256=teacher_meta["data_sha256"],
        best_step=best_step,
        best_delta_file=delta_path.name,
        best_delta_sha256=delta_sha,
        best_delta_norms=delta_norms(named),
        step0_r2=dict(mean_nll=ev0["mean_nll"], acc=ev0["acc"], by_family=ev0["by_family"]),
        best_r2=best_r2,
        best_r3=best_r3,
        best_r1_8=dict(mean_nll=best_r1["mean_nll"], acc=best_r1["acc"]),
        history=history,
        elapsed_s=elapsed_s,
        peak_allocated=peak,
    )
    payload = gzip.compress(json.dumps(receipt, allow_nan=False, sort_keys=True).encode())
    rcpt_path = out_dir / f"{args.name}_receipt.json.gz"
    rcpt_path.write_bytes(payload)
    rcpt_sha = hashlib.sha256(payload).hexdigest()
    (out_dir / f"{args.name}_receipt.json.gz.sha256").write_text(rcpt_sha + "\n")
    print(
        f"G3_ARM_DONE {args.name} best_step={best_step} "
        f"R2={best_r2['mean_nll']:.4f}(acc={best_r2['acc']:.3f}) "
        f"R3={best_r3['mean_nll']:.4f}(acc={best_r3['acc']:.3f}) "
        f"R1_8={best_r1['mean_nll']:.4f} "
        f"delta_sha={delta_sha[:12]} elapsed_s={elapsed_s:.1f} peak_GiB={peak/2**30:.2f}",
        flush=True,
    )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", required=True, choices=["gate", "train"])
    ap.add_argument("--model", default="B", choices=["B", "M"])
    ap.add_argument("--train-data", default="formal_train.jsonl")
    ap.add_argument("--dev-data", default="formal_dev.jsonl")
    ap.add_argument("--teachers", default="g3_teachers_B.json.gz")
    ap.add_argument("--out-dir", default="g3_out")
    # train args
    ap.add_argument("--name")
    ap.add_argument("--scope", choices=["l06_v_forget", "ctrl_all", "ctrl_all_lora"])
    ap.add_argument("--objective", choices=["c22_hard", "c32_hard", "c32_kl", "gt_ref"])
    ap.add_argument("--epochs", type=int, default=2)
    ap.add_argument("--lr", type=float, default=3e-4)
    ap.add_argument("--microbatch", type=int, default=4)
    ap.add_argument("--grad-accum", type=int, default=4)
    ap.add_argument("--seed", type=int, default=4090)
    ap.add_argument("--eval-every", type=int, default=8)
    args = ap.parse_args()

    root = pathlib.Path(__file__).resolve().parent
    pins = json.loads((root / "pins.json").read_text())
    fast_verify_model_dir(root / "models" / args.model, pins[args.model])
    tok = tokenizers.Tokenizer.from_file(str(root / "models/B/tokenizer.json"))
    train_items = load_dataset(root, tok, args.train_data)
    dev_items = load_dataset(root, tok, args.dev_data)
    tmeta, tby_id = load_teachers(root, args.teachers)

    if args.mode == "gate":
        run_gate(root, args, pins[args.model], tok, train_items, dev_items, tby_id)
    else:
        assert args.name and args.scope and args.objective
        run_train(root, args, pins[args.model], tok, train_items, dev_items, tmeta, tby_id)


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Diagnostic: short_core_4_indep with open merge gate (alpha_init=0.55, tanh~0.50).

Resolves why zero-init alpha_merge plateaued at ~0.017-0.020 in d3_results.json
and compares best_dev_pass vs ep3 (lowest dev_nll) checkpoints plus causal interventions.
Writes strictly to d3/d3_open_gate_results.json (never touches d3_results.json).
"""
import gc
import hashlib
import json
import math
import pathlib
import random
import sys
import time

import tokenizers
import torch
import torch.nn.functional as F

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import d3_models as DM
import d3_train_and_eval as T


def eval_with_interventions(model, test_items, tok, eos_id, nl_ids, eval_bs=16, max_new=28):
    nlls_te, _ = T.eval_teacher_forced_nll(model, test_items, bs=eval_bs)
    grades_te, gtxt_te, ms_te = T.eval_greedy_gen(model, test_items, tok, eos_id, nl_ids, bs=eval_bs, max_new=max_new)
    te_rec = T.summarize_eval(test_items, grades_te, nlls_te, gtxt_te, ms_te)
    ivs = {}
    for iv in ("mismatch_state", "zero_p2"):
        nlls_iv, _ = T.eval_teacher_forced_nll(model, test_items, bs=eval_bs, intervene=iv)
        grades_iv, gtxt_iv, ms_iv = T.eval_greedy_gen(model, test_items, tok, eos_id, nl_ids, bs=eval_bs, max_new=max_new, intervene=iv)
        ivs[iv] = T.summarize_eval(test_items, grades_iv, nlls_iv, gtxt_iv, ms_iv)
    return te_rec, ivs


def gate_stats(model):
    a = model.bridge.alpha_merge.detach().float()
    return dict(
        alpha_mean=a.mean().item(),
        alpha_abs_mean=a.abs().mean().item(),
        alpha_tanh_mean=torch.tanh(a).mean().item(),
        alpha_tanh_abs_mean=torch.tanh(a).abs().mean().item(),
        alpha_max_abs=a.abs().max().item(),
    )


def main():
    t0 = time.monotonic()
    root = pathlib.Path(__file__).resolve().parent
    d3_dir = root / "d3"
    seed = 4090
    epochs = 3
    eff_bs = 16
    mb = 4
    ga = eff_bs // mb
    lr = 3e-5
    bridge_lr = 5e-3
    eval_bs = 16
    max_new = 28
    alpha_init = 0.55

    tok = tokenizers.Tokenizer.from_file(str(pathlib.Path(T.MODEL_DIR) / "tokenizer.json"))
    eos_id = tok.token_to_id("<|endoftext|>") or tok.token_to_id("<|im_end|>") or 151643
    nl_ids = {i for s in ("\n", "\n\n", " \n") for i in [tok.encode(s, add_special_tokens=False).ids[0]] if len(tok.encode(s, add_special_tokens=False).ids) == 1}

    train_items = T.build_balanced_subset(T.load_tokenized(d3_dir / "d3_train.jsonl", tok, eos_id), 128, 128, seed=seed)
    dev_items = T.load_tokenized(d3_dir / "d3_dev.jsonl", tok, eos_id)
    test_items = T.load_tokenized(d3_dir / "d3_test.jsonl", tok, eos_id)
    print(f"OPEN_GATE_DIAG train={len(train_items)} dev={len(dev_items)} test={len(test_items)} alpha_init={alpha_init}", flush=True)

    T.set_seed(seed)
    torch.cuda.reset_peak_memory_stats()
    model = DM.HybridLoopModel(T.MODEL_DIR, "short_core_4_indep", dtype=torch.bfloat16, device="cuda", grad_ckpt=True)
    with torch.no_grad():
        model.bridge.alpha_merge.fill_(alpha_init)
    init_gs = gate_stats(model)
    print(f"  init gate: {init_gs}", flush=True)

    base_params, bridge_params, n_params = T.configure_master_weights(model)
    opt = T.FP32MasterAdamW(base_params, bridge_params, lr=lr, bridge_lr=bridge_lr, betas=(0.9, 0.95), wd=0.01)
    trainable = base_params + bridge_params

    total_steps = math.ceil(len(train_items) / eff_bs) * epochs
    warmup_steps = max(1, int(round(0.10 * total_steps)))

    def lr_mult_at(s):
        if s < warmup_steps:
            return (s + 1) / warmup_steps
        prog = (s - warmup_steps) / max(1, total_steps - warmup_steps)
        return 0.1 + 0.9 * 0.5 * (1.0 + math.cos(math.pi * min(1.0, prog)))

    rng = random.Random(seed)
    step = 0
    best_score = (-1.0, -1e9)
    best_epoch = 0
    best_snap = None
    history = []
    t_train0 = time.monotonic()

    for ep in range(1, epochs + 1):
        model.train()
        batches = T.make_length_bucketed_batches(train_items, mb, rng)
        ep_loss = 0.0
        t_ep = time.monotonic()
        for p in trainable:
            p.grad = None
        for bi, b_idxs in enumerate(batches):
            x, am, w = T.collate_train(train_items, b_idxs, pad_id=0, device="cuda")
            logits = model(x, am)
            ce = F.cross_entropy(logits[:, :-1].reshape(-1, logits.shape[-1]).float(), x[:, 1:].reshape(-1), reduction="none").view(len(b_idxs), -1)
            loss = (ce * w).sum() / w.sum().clamp_min(1.0)
            (loss / ga).backward()
            ep_loss += loss.item()
            if (bi + 1) % ga == 0 or (bi + 1) == len(batches):
                opt.set_lr(lr_mult_at(step))
                gn = opt.step(1.0)
                if step == 0:
                    print(f"    step 1 grad_norm={gn:.4f} gate={gate_stats(model)}", flush=True)
                step += 1

        nlls_dv, _ = T.eval_teacher_forced_nll(model, dev_items, bs=eval_bs)
        grades_dv, _, _ = T.eval_greedy_gen(model, dev_items, tok, eos_id, nl_ids, bs=eval_bs, max_new=max_new)
        dv_sum = T.summarize_eval(dev_items, grades_dv, nlls_dv)["summary"]
        gs = gate_stats(model)
        h_rec = dict(
            epoch=ep, steps=step, train_loss=ep_loss / len(batches), epoch_s=time.monotonic() - t_ep,
            dev_pass=dv_sum["ALL"]["pass_rate"], dev_in=dv_sum["in_depth"]["pass_rate"],
            dev_ex=dv_sum["extrap"]["pass_rate"], dev_nll=dv_sum["ALL"]["mean_nll"],
            **gs,
        )
        history.append(h_rec)
        print(
            f"  ep{ep}: loss={h_rec['train_loss']:.4f} ({h_rec['epoch_s']:.1f}s) "
            f"alpha_mean={gs['alpha_mean']:.4f} alpha_abs={gs['alpha_abs_mean']:.4f} tanh_abs={gs['alpha_tanh_abs_mean']:.4f} "
            f"| dev ALL={h_rec['dev_pass']:.4f} nll={h_rec['dev_nll']:.4f}",
            flush=True,
        )
        sc = (h_rec["dev_pass"], -h_rec["dev_nll"])
        if sc > best_score:
            best_score = sc
            best_epoch = ep
            best_snap = T.snapshot_fp32_to_bf16_cpu(model)

    train_s = time.monotonic() - t_train0
    peak_gb = torch.cuda.max_memory_allocated() / 2**30
    del opt, trainable, base_params, bridge_params
    gc.collect(); torch.cuda.empty_cache()

    # Evaluate ep3 (final checkpoint) with interventions
    print(f"  Evaluating ep3 (final) checkpoint on test (peak={peak_gb:.2f}G, train={train_s:.1f}s)...", flush=True)
    ep3_gs = gate_stats(model)
    ep3_test, ep3_ivs = eval_with_interventions(model, test_items, tok, eos_id, nl_ids, eval_bs=eval_bs, max_new=max_new)
    print(f"  EP3 TEST ALL={ep3_test['summary']['ALL']['pass_rate']:.4f} in={ep3_test['summary']['in_depth']['pass_rate']:.4f} ex={ep3_test['summary']['extrap']['pass_rate']:.4f} NEG={ep3_test['summary']['NEG']['pass_rate']:.4f} nll={ep3_test['summary']['ALL']['mean_nll']:.4f}", flush=True)
    for iv, rec in ep3_ivs.items():
        print(f"    EP3 INTERVENE [{iv:<14}] ALL={rec['summary']['ALL']['pass_rate']:.4f} in={rec['summary']['in_depth']['pass_rate']:.4f} ex={rec['summary']['extrap']['pass_rate']:.4f} nll={rec['summary']['ALL']['mean_nll']:.4f}", flush=True)

    best_eval = None
    if best_epoch != epochs:
        print(f"  Evaluating best_dev_pass ep{best_epoch} checkpoint on test...", flush=True)
        T.restore_from_bf16_cpu(model, best_snap)
        b_gs = gate_stats(model)
        b_test, b_ivs = eval_with_interventions(model, test_items, tok, eos_id, nl_ids, eval_bs=eval_bs, max_new=max_new)
        print(f"  BEST(ep{best_epoch}) TEST ALL={b_test['summary']['ALL']['pass_rate']:.4f} in={b_test['summary']['in_depth']['pass_rate']:.4f} ex={b_test['summary']['extrap']['pass_rate']:.4f} NEG={b_test['summary']['NEG']['pass_rate']:.4f} nll={b_test['summary']['ALL']['mean_nll']:.4f}", flush=True)
        for iv, rec in b_ivs.items():
            print(f"    BEST INTERVENE [{iv:<14}] ALL={rec['summary']['ALL']['pass_rate']:.4f} in={rec['summary']['in_depth']['pass_rate']:.4f} ex={rec['summary']['extrap']['pass_rate']:.4f} nll={rec['summary']['ALL']['mean_nll']:.4f}", flush=True)
        best_eval = dict(epoch=best_epoch, gate=b_gs, test=b_test, interventions=b_ivs)
    else:
        best_eval = dict(epoch=best_epoch, gate=ep3_gs, test=ep3_test, interventions=ep3_ivs)

    out = dict(
        arm="short_core_4_indep_open",
        args=dict(epochs=epochs, eff_bs=eff_bs, mb=mb, lr=lr, bridge_lr=bridge_lr, seed=seed, alpha_init=alpha_init, per_task_main=128, n_neg=128),
        trainable_params=n_params,
        train_s=train_s,
        elapsed_s=time.monotonic() - t0,
        peak_GiB=peak_gb,
        init_gate=init_gs,
        best_epoch=best_epoch,
        history=history,
        ep3=dict(epoch=epochs, gate=ep3_gs, test=ep3_test, interventions=ep3_ivs),
        best_dev_pass=best_eval,
    )
    out_path = d3_dir / "d3_open_gate_results.json"
    raw_b = (json.dumps(out, indent=2, sort_keys=True) + "\n").encode()
    out_path.write_bytes(raw_b)
    sha = hashlib.sha256(raw_b).hexdigest()
    (d3_dir / "d3_open_gate_results.json.sha256").write_text(sha + "\n")
    print(f"\nOPEN_GATE_DONE {sha} elapsed_s={out['elapsed_s']:.1f}", flush=True)


if __name__ == "__main__":
    main()

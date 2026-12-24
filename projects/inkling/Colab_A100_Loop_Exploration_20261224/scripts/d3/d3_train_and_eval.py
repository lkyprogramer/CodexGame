#!/usr/bin/env python3
"""Direction 3: Short Core + Bounded-Write Workspace Training, Eval & Causal Intervention.

7 controlled arms on Qwen/Qwen3.5-2B-Base (native 3:1 GDN+FullAttn hybrid, 24 layers, H=2048):
  - stock_zs
  - nonloop_24
  - param_matched_res
  - compute_matched_twin_28
  - short_core_4_indep
  - short_core_8_indep
  - short_core_4_bounded_write

Evaluates real greedy generation graded by frozen evalset.py (3-state pass/fail/unknown)
+ teacher-forced answer NLL on held-out d3_test.jsonl (n=400: 300 in-depth + 100 depth-extrap).
Runs causal state-usage intervention (normal vs mismatch_state vs zero_p2) on all 3 looped arms.
"""
import argparse
import gc
import hashlib
import json
import math
import pathlib
import random
import shutil
import statistics
import sys
import time

import tokenizers
import torch
import torch.nn.functional as F

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import d3_models as DM
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent / "d3"))
import evalset as E

MODEL_DIR = "/content/ib-20261223134719-3fffbd/models/qwen3_5_2b_base"
ARMS_ALL = [
    "stock_zs",
    "nonloop_24",
    "param_matched_res",
    "compute_matched_twin_28",
    "short_core_4_indep",
    "short_core_8_indep",
    "short_core_4_bounded_write",
]
LOOPED_ARMS = {"short_core_4_indep", "short_core_8_indep", "short_core_4_bounded_write"}


def set_seed(seed: int):
    random.seed(seed)
    torch.manual_seed(seed)
    torch.cuda.manual_seed_all(seed)


def fmt_ans(row: dict) -> str:
    a = row["answer"]
    return ", ".join(str(x) for x in a) if isinstance(a, list) else str(a)


def is_extrap(row: dict) -> bool:
    t = row["meta"]["task"]
    d = row["depth"]
    return (t in ("F1.perm", "F1.reg") and d >= 16) or (t == "F2" and d >= 8) or (t == "F3" and d >= 6)


def load_tokenized(path: pathlib.Path, tok, eos_id: int):
    rows = [json.loads(l) for l in path.read_text().splitlines() if l.strip()]
    items = []
    for r in rows:
        p_txt = r["prompt"] + "\nANSWER: "
        a_txt = fmt_ans(r)
        p_ids = tok.encode(p_txt, add_special_tokens=False).ids
        a_ids = tok.encode(a_txt, add_special_tokens=False).ids + [eos_id]
        # Note: evalset prompt ends with "ANSWER: <value>"; we feed r["prompt"] + "\nANSWER: "
        items.append(dict(
            row=r,
            p_ids=p_ids,
            a_ids=a_ids,
            full_ids=p_ids + a_ids,
            ans_start=len(p_ids),
            extrap=is_extrap(r),
        ))
    return items


def make_length_bucketed_batches(items: list[dict], mb: int, rng: random.Random):
    """Sort by length with small jitter so batches minimize padding while preserving stochasticity."""
    idxs = list(range(len(items)))
    idxs.sort(key=lambda i: len(items[i]["full_ids"]) + rng.randint(-16, 16))
    batches = [idxs[i : i + mb] for i in range(0, len(idxs), mb)]
    rng.shuffle(batches)
    return batches


def collate_train(items: list[dict], idxs: list[int], pad_id: int = 0, device="cuda"):
    B = len(idxs)
    L_max = max(len(items[i]["full_ids"]) for i in idxs)
    x = torch.full((B, L_max), pad_id, device=device, dtype=torch.long)
    am = torch.zeros((B, L_max), device=device, dtype=torch.long)
    w = torch.zeros((B, L_max - 1), device=device, dtype=torch.float32)
    for b, idx in enumerate(idxs):
        it = items[idx]
        seq = it["full_ids"]
        L = len(seq)
        x[b, :L] = torch.tensor(seq, device=device, dtype=torch.long)
        am[b, :L] = 1
        # Target at pos t is seq[t+1]: weight 1.0 on answer tokens (+ EOS), 0.05 on prompt tokens
        ast = it["ans_start"]
        if ast > 1:
            w[b, : ast - 1] = 0.05
        w[b, max(0, ast - 1) : L - 1] = 1.0
    return x, am, w


@torch.no_grad()
def eval_teacher_forced_nll(model: DM.HybridLoopModel, items: list[dict], bs: int = 8, intervene: str = "none"):
    model.eval()
    # Sort by length for fast minimal padding, then map back to original index
    order = sorted(range(len(items)), key=lambda i: len(items[i]["full_ids"]))
    ans_nlls = [0.0] * len(items)
    ans_toks = [0] * len(items)
    for s_idx in range(0, len(order), bs):
        idxs = order[s_idx : s_idx + bs]
        # Avoid bs==1 for mismatch_state by borrowing partner if needed (only happens at tail)
        B = len(idxs)
        L_max = max(len(items[i]["full_ids"]) for i in idxs)
        x = torch.zeros((B, L_max), device="cuda", dtype=torch.long)
        am = torch.zeros((B, L_max), device="cuda", dtype=torch.long)
        for b, idx in enumerate(idxs):
            seq = items[idx]["full_ids"]
            x[b, : len(seq)] = torch.tensor(seq, device="cuda", dtype=torch.long)
            am[b, : len(seq)] = 1
        logits = model(x, am, intervene=intervene if B > 1 else "none")
        for b, idx in enumerate(idxs):
            it = items[idx]
            st = it["ans_start"] - 1
            en = len(it["full_ids"]) - 1
            lg = logits[b, st:en].float()
            tg = x[b, st + 1 : en + 1]
            ce = F.cross_entropy(lg, tg, reduction="sum").item()
            ans_nlls[idx] = ce / max(1, en - st)
            ans_toks[idx] = en - st
    return ans_nlls, ans_toks


@torch.no_grad()
def eval_greedy_gen(model: DM.HybridLoopModel, items: list[dict], tok, eos_id: int, nl_ids: set[int], bs: int = 8, max_new: int = 28, intervene: str = "none"):
    """Exact greedy decode (use_cache=False for 100% parity across all 7 arms incl. bounded-write & mismatch_state!)."""
    model.eval()
    order = sorted(range(len(items)), key=lambda i: len(items[i]["p_ids"]))
    grades = [""] * len(items)
    gen_texts = [""] * len(items)
    t0 = time.monotonic()
    for s_idx in range(0, len(order), bs):
        idxs = order[s_idx : s_idx + bs]
        B = len(idxs)
        p_lens = [len(items[i]["p_ids"]) for i in idxs]
        max_p = max(p_lens)
        x = torch.zeros((B, max_p + max_new), device="cuda", dtype=torch.long)
        am = torch.zeros((B, max_p + max_new), device="cuda", dtype=torch.long)
        cur_lens = list(p_lens)
        done = [False] * B
        gen_toks = [[] for _ in range(B)]
        for b, idx in enumerate(idxs):
            p = items[idx]["p_ids"]
            x[b, : len(p)] = torch.tensor(p, device="cuda", dtype=torch.long)
            am[b, : len(p)] = 1

        for _step in range(max_new):
            if all(done):
                break
            cur_max = max(cur_lens)
            logits = model(x[:, :cur_max], am[:, :cur_max], intervene=intervene if B > 1 else "none")
            pos = torch.tensor([cl - 1 for cl in cur_lens], device="cuda", dtype=torch.long)
            next_tok = logits[torch.arange(B, device="cuda"), pos].float().argmax(dim=-1).tolist()
            for b in range(B):
                if done[b]:
                    continue
                t = next_tok[b]
                if t == eos_id or t in nl_ids:
                    done[b] = True
                    continue
                gen_toks[b].append(t)
                x[b, cur_lens[b]] = t
                am[b, cur_lens[b]] = 1
                cur_lens[b] += 1
        for b, idx in enumerate(idxs):
            txt = tok.decode(gen_toks[b]).strip().splitlines()[0] if gen_toks[b] else ""
            # Only grade the exact final ANSWER line
            grades[idx] = E.grade(items[idx]["row"], "ANSWER: " + txt) if txt else "unknown"
            gen_texts[idx] = txt
    torch.cuda.synchronize()
    elapsed_ms = (time.monotonic() - t0) * 1000.0
    return grades, gen_texts, elapsed_ms / len(items)


def summarize_eval(items, grades, nlls, gen_texts=None, ms_per_item=0.0):
    def agg(sub):
        if not sub:
            return dict(n=0, pass_rate=0.0, unknown_rate=0.0, mean_nll=0.0)
        n = len(sub)
        np = sum(1 for i in sub if grades[i] == "pass")
        nu = sum(1 for i in sub if grades[i] == "unknown")
        return dict(n=n, n_pass=np, pass_rate=np / n, unknown_rate=nu / n, mean_nll=statistics.mean(nlls[i] for i in sub))

    by_slice = dict(
        ALL=agg(list(range(len(items)))),
        in_depth=agg([i for i, it in enumerate(items) if not it["extrap"]]),
        extrap=agg([i for i, it in enumerate(items) if it["extrap"]]),
    )
    for task in ("F1.perm", "F1.reg", "F2", "F3", "NEG"):
        by_slice[task] = agg([i for i, it in enumerate(items) if it["row"]["meta"]["task"] == task])
        ex_i = [i for i, it in enumerate(items) if it["row"]["meta"]["task"] == task and it["extrap"]]
        if ex_i:
            by_slice[f"{task}_extrap"] = agg(ex_i)

    rec = dict(summary=by_slice, ms_per_item=ms_per_item)
    if gen_texts is not None:
        rec["per_item"] = [
            dict(
                id=it["row"]["id"],
                task=it["row"]["meta"]["task"],
                depth=it["row"]["depth"],
                extrap=it["extrap"],
                grade=grades[i],
                nll=nlls[i],
                gen=gen_texts[i][:80],
            )
            for i, it in enumerate(items)
        ]
    return rec


class FP32MasterAdamW:
    """Keeps model & gradients in native BF16 (zero autocast/conv1d dtype issues, max speed!)
    while maintaining exact FP32 master weights & AdamW moments with differential LR groups."""

    def __init__(self, base_params: list, bridge_params: list, lr: float = 3e-5, bridge_lr: float = 5e-3, betas=(0.9, 0.95), wd: float = 0.01):
        self.bf16_params = list(base_params) + list(bridge_params)
        fp_base = [p.detach().float().clone().requires_grad_(True) for p in base_params]
        fp_bridge = [p.detach().float().clone().requires_grad_(True) for p in bridge_params]
        self.fp32_params = fp_base + fp_bridge
        groups = [dict(params=fp_base, lr=lr, weight_decay=wd)]
        self.base_lrs = [lr]
        if fp_bridge:
            groups.append(dict(params=fp_bridge, lr=bridge_lr, weight_decay=0.0))
            self.base_lrs.append(bridge_lr)
        self.opt = torch.optim.AdamW(groups, betas=betas)

    def set_lr(self, mult: float):
        for pg, blr in zip(self.opt.param_groups, self.base_lrs):
            pg["lr"] = blr * mult

    def step(self, max_norm: float = 1.0):
        for bp, fp in zip(self.bf16_params, self.fp32_params):
            if bp.grad is not None:
                fp.grad = bp.grad.float()
            else:
                fp.grad = None
        gn = torch.nn.utils.clip_grad_norm_(self.fp32_params, max_norm).item()
        self.opt.step()
        with torch.no_grad():
            for bp, fp in zip(self.bf16_params, self.fp32_params):
                bp.copy_(fp.to(bp.dtype))
        self.opt.zero_grad(set_to_none=True)
        for bp in self.bf16_params:
            bp.grad = None
        return gn


def configure_master_weights(model: DM.HybridLoopModel):
    """Freeze embed_tokens (tied lm_head) uniformly across ALL arms; split bridge.* vs backbone/twin."""
    model.backbone.embed_tokens.weight.requires_grad_(False)
    base_params, bridge_params = [], []
    for name, p in model.named_parameters():
        if name == "backbone.embed_tokens.weight":
            continue
        p.requires_grad_(True)
        if name.startswith("bridge."):
            bridge_params.append(p)
        else:
            base_params.append(p)
    n_total = sum(p.numel() for p in base_params) + sum(p.numel() for p in bridge_params)
    return base_params, bridge_params, n_total


def snapshot_fp32_to_bf16_cpu(model: DM.HybridLoopModel) -> dict:
    return {k: v.detach().cpu().to(torch.bfloat16).clone() for k, v in model.named_parameters() if v.requires_grad}


def restore_from_bf16_cpu(model: DM.HybridLoopModel, snap: dict):
    with torch.no_grad():
        for k, v in model.named_parameters():
            if k in snap:
                v.copy_(snap[k].to(device=v.device, dtype=v.dtype))


def build_balanced_subset(items: list[dict], per_task_main: int, n_neg: int, seed: int = 4090):
    rng = random.Random(seed)
    by_t = {}
    for it in items:
        by_t.setdefault(it["row"]["meta"]["task"], []).append(it)
    out = []
    for t in ("F1.perm", "F1.reg", "F2", "F3", "NEG"):
        lst = list(by_t.get(t, []))
        rng.shuffle(lst)
        k = n_neg if t == "NEG" else per_task_main
        out.extend(lst[:k])
    rng.shuffle(out)
    return out


def run_arm(arm: str, train_items, dev_items, test_items, tok, eos_id, nl_ids, epochs=3, eff_bs=16, lr=3e-5, bridge_lr=5e-3, seed=4090, eval_bs=16, max_new=28):
    print(f"\n==================== D3 ARM: {arm} ====================", flush=True)
    t_arm = time.monotonic()
    set_seed(seed)
    torch.cuda.reset_peak_memory_stats()
    use_ckpt = (arm != "stock_zs")
    model = DM.HybridLoopModel(MODEL_DIR, arm, dtype=torch.bfloat16, device="cuda", grad_ckpt=use_ckpt)
    dev_eval_bs = 4 if arm == "short_core_4_bounded_write" else eval_bs
    test_eval_bs = 8 if arm == "short_core_4_bounded_write" else eval_bs

    if arm == "stock_zs":
        nlls_te, _ = eval_teacher_forced_nll(model, test_items, bs=test_eval_bs)
        grades_te, gtxt_te, ms_te = eval_greedy_gen(model, test_items, tok, eos_id, nl_ids, bs=test_eval_bs, max_new=max_new)
        te_rec = summarize_eval(test_items, grades_te, nlls_te, gtxt_te, ms_te)
        print(f"  stock_zs TEST ALL={te_rec['summary']['ALL']['pass_rate']:.4f} in={te_rec['summary']['in_depth']['pass_rate']:.4f} ex={te_rec['summary']['extrap']['pass_rate']:.4f} nll={te_rec['summary']['ALL']['mean_nll']:.4f} ({ms_te:.1f} ms/it)", flush=True)
        out = dict(arm=arm, trainable_params=0, train_s=0.0, best_epoch=0, peak_GiB=torch.cuda.max_memory_allocated() / 2**30, test=te_rec)
        del model; gc.collect(); torch.cuda.empty_cache()
        return out

    mb = 1 if arm == "short_core_4_bounded_write" else (2 if arm == "compute_matched_twin_28" else 4)
    ga = eff_bs // mb
    base_params, bridge_params, n_params = configure_master_weights(model)
    opt = FP32MasterAdamW(base_params, bridge_params, lr=lr, bridge_lr=bridge_lr, betas=(0.9, 0.95), wd=0.01)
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
        batches = make_length_bucketed_batches(train_items, mb, rng)
        ep_loss = 0.0
        n_opt = 0
        t_ep = time.monotonic()
        for p in trainable:
            p.grad = None
        for bi, b_idxs in enumerate(batches):
            x, am, w = collate_train(train_items, b_idxs, pad_id=0, device="cuda")
            logits = model(x, am)
            ce = F.cross_entropy(logits[:, :-1].reshape(-1, logits.shape[-1]).float(), x[:, 1:].reshape(-1), reduction="none").view(len(b_idxs), -1)
            loss = (ce * w).sum() / w.sum().clamp_min(1.0)
            (loss / ga).backward()
            ep_loss += loss.item()

            if (bi + 1) % ga == 0 or (bi + 1) == len(batches):
                opt.set_lr(lr_mult_at(step))
                gn = opt.step(1.0)
                if step == 0:
                    a0 = model.bridge.alpha_merge.detach().float().abs().mean().item() if model.bridge is not None else 0.0
                    print(f"    step 1 grad_norm={gn:.4f} alpha_abs_mean={a0:.5f}", flush=True)
                step += 1
                n_opt += 1

        # Eval on dev
        nlls_dv, _ = eval_teacher_forced_nll(model, dev_items, bs=dev_eval_bs)
        grades_dv, _, _ = eval_greedy_gen(model, dev_items, tok, eos_id, nl_ids, bs=dev_eval_bs, max_new=max_new)
        dv_sum = summarize_eval(dev_items, grades_dv, nlls_dv)["summary"]
        alpha_norm = model.bridge.alpha_merge.detach().float().abs().mean().item() if model.bridge is not None else 0.0
        h_rec = dict(
            epoch=ep, steps=step, train_loss=ep_loss / len(batches), epoch_s=time.monotonic() - t_ep,
            dev_pass=dv_sum["ALL"]["pass_rate"], dev_in=dv_sum["in_depth"]["pass_rate"],
            dev_ex=dv_sum["extrap"]["pass_rate"], dev_nll=dv_sum["ALL"]["mean_nll"],
            alpha_abs_mean=alpha_norm,
        )
        history.append(h_rec)
        print(f"  ep{ep}: loss={h_rec['train_loss']:.4f} ({h_rec['epoch_s']:.1f}s) alpha={alpha_norm:.4f} | dev ALL={h_rec['dev_pass']:.4f} nll={h_rec['dev_nll']:.4f}", flush=True)
        sc = (h_rec["dev_pass"], -h_rec["dev_nll"])
        if sc > best_score:
            best_score = sc
            best_epoch = ep
            best_snap = snapshot_fp32_to_bf16_cpu(model)

    train_s = time.monotonic() - t_train0
    peak_gb = torch.cuda.max_memory_allocated() / 2**30
    restore_from_bf16_cpu(model, best_snap)

    # Free optimizer memory before final test + intervention evals
    del opt, trainable, base_params, bridge_params, best_snap
    gc.collect(); torch.cuda.empty_cache()

    nlls_te, _ = eval_teacher_forced_nll(model, test_items, bs=test_eval_bs)
    grades_te, gtxt_te, ms_te = eval_greedy_gen(model, test_items, tok, eos_id, nl_ids, bs=test_eval_bs, max_new=max_new)
    te_rec = summarize_eval(test_items, grades_te, nlls_te, gtxt_te, ms_te)
    print(f"  BEST {arm} (ep{best_epoch}, peak={peak_gb:.2f}G, train={train_s:.1f}s) TEST ALL={te_rec['summary']['ALL']['pass_rate']:.4f} in={te_rec['summary']['in_depth']['pass_rate']:.4f} ex={te_rec['summary']['extrap']['pass_rate']:.4f} NEG={te_rec['summary']['NEG']['pass_rate']:.4f} nll={te_rec['summary']['ALL']['mean_nll']:.4f} ({ms_te:.1f} ms/it)", flush=True)

    interventions = {}
    if arm in LOOPED_ARMS:
        for iv in ("mismatch_state", "zero_p2"):
            nlls_iv, _ = eval_teacher_forced_nll(model, test_items, bs=test_eval_bs, intervene=iv)
            grades_iv, gtxt_iv, ms_iv = eval_greedy_gen(model, test_items, tok, eos_id, nl_ids, bs=test_eval_bs, max_new=max_new, intervene=iv)
            iv_rec = summarize_eval(test_items, grades_iv, nlls_iv, gtxt_iv, ms_iv)
            interventions[iv] = iv_rec
            print(f"    INTERVENE [{iv:<14}] ALL={iv_rec['summary']['ALL']['pass_rate']:.4f} in={iv_rec['summary']['in_depth']['pass_rate']:.4f} ex={iv_rec['summary']['extrap']['pass_rate']:.4f} nll={iv_rec['summary']['ALL']['mean_nll']:.4f}", flush=True)

    out = dict(
        arm=arm,
        trainable_params=n_params,
        train_s=train_s,
        elapsed_s=time.monotonic() - t_arm,
        best_epoch=best_epoch,
        peak_GiB=peak_gb,
        history=history,
        test=te_rec,
        interventions=interventions,
    )
    del model
    gc.collect(); torch.cuda.empty_cache()
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--epochs", type=int, default=3)
    ap.add_argument("--eff-bs", type=int, default=16)
    ap.add_argument("--lr", type=float, default=3e-5)
    ap.add_argument("--bridge-lr", type=float, default=5e-3)
    ap.add_argument("--seed", type=int, default=4090)
    ap.add_argument("--eval-bs", type=int, default=16)
    ap.add_argument("--per-task-main", type=int, default=0, help="0=all 2600 train items; >0 builds balanced subset")
    ap.add_argument("--n-neg", type=int, default=160)
    ap.add_argument("--arms", type=str, default=",".join(ARMS_ALL))
    args = ap.parse_args()

    t0 = time.monotonic()
    root = pathlib.Path(__file__).resolve().parent
    d3_dir = root / "d3"
    tok = tokenizers.Tokenizer.from_file(str(pathlib.Path(MODEL_DIR) / "tokenizer.json"))
    eos_id = tok.token_to_id("<|endoftext|>") or tok.token_to_id("<|im_end|>") or 151643
    nl_ids = {i for s in ("\n", "\n\n", " \n") for i in [tok.encode(s, add_special_tokens=False).ids[0]] if len(tok.encode(s, add_special_tokens=False).ids) == 1}
    print(f"TOK_OK eos_id={eos_id} nl_ids={sorted(nl_ids)}", flush=True)

    train_items = load_tokenized(d3_dir / "d3_train.jsonl", tok, eos_id)
    if args.per_task_main > 0:
        train_items = build_balanced_subset(train_items, args.per_task_main, args.n_neg, seed=args.seed)
    dev_items = load_tokenized(d3_dir / "d3_dev.jsonl", tok, eos_id)
    test_items = load_tokenized(d3_dir / "d3_test.jsonl", tok, eos_id)
    print(f"DATA_LOADED train={len(train_items)} dev={len(dev_items)} test={len(test_items)}", flush=True)

    chosen_arms = [a.strip() for a in args.arms.split(",") if a.strip()]
    out_path = d3_dir / "d3_results.json"
    drv = pathlib.Path("/content/drive/MyDrive/colab-lab/qwen4/runs/inkling2/ib-20261223134719-3fffbd/d3")
    if out_path.exists():
        results = json.loads(out_path.read_text())
        results.setdefault("args_by_arm", {})
    else:
        results = dict(args=vars(args), args_by_arm={}, eos_id=eos_id, arms={})

    for arm in chosen_arms:
        res = run_arm(
            arm, train_items, dev_items, test_items, tok, eos_id, nl_ids,
            epochs=args.epochs, eff_bs=args.eff_bs, lr=args.lr, bridge_lr=args.bridge_lr, seed=args.seed, eval_bs=args.eval_bs,
        )
        results["arms"][arm] = res
        results["args_by_arm"][arm] = vars(args)
        results["elapsed_s"] = time.monotonic() - t0
        # Incremental checkpoint save after every arm!
        raw_b = (json.dumps(results, indent=2, sort_keys=True) + "\n").encode()
        out_path.write_bytes(raw_b)
        sha = hashlib.sha256(raw_b).hexdigest()
        (d3_dir / "d3_results.json.sha256").write_text(sha + "\n")
        if drv.exists():
            shutil.copy2(out_path, drv / out_path.name)
            shutil.copy2(d3_dir / "d3_results.json.sha256", drv / "d3_results.json.sha256")

    print(f"\nD3_ALL_DONE {sha} elapsed_s={results['elapsed_s']:.1f}", flush=True)


if __name__ == "__main__":
    main()

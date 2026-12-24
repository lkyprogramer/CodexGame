#!/usr/bin/env python3
"""Direction 2 Phase 2: Controlled DFlash2 fine-tuning on offline 36-visit R2 taps.

Arms (all initialized from official incoai/Inkling-2-Mini-DFlash2@4f9088e):
  1. d2_zs              : zero-shot baseline
  2. d2_fc_only_dpace   : fc + hidden_norm only, D-PACE (alpha=0.35), lr=2e-4, 3 ep, seed=4090
  3. d2_full_uniform    : fc + hidden_norm + 5 layers + norm (sel frozen), Uniform, lr=3e-5, 2 ep, seed=4090
  4. d2_full_dpace      : same as #3, D-PACE (alpha=0.35), lr=3e-5, 2 ep, seed=4090
  5. d2_full_dpace_sel  : same as #4 + unfreeze candidate_selector.hidden_projection + 0.25 * selector CE
  6. d2_full_dpace_s4091: 2nd seed (4091) of #4

Precision note: trainable parameters are promoted to FP32 master weights during training
(forward runs inside bf16 autocast) to prevent bf16 weight-update underflow at lr=3e-5.
The winning checkpoint is cast back to bfloat16 with exact original 81 tensor keys/dtypes.
"""
import argparse
import copy
import gc
import hashlib
import json
import math
import pathlib
import random
import statistics
import sys
import time

import torch
import torch.nn as nn
import torch.nn.functional as F
from safetensors.torch import load_file, save_file

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import d2_dflash2_model as D2

DF2_DIR = "models/dflash2_4f9088e"
DF2_SHA = "217980ab00d116693fa5946df7bbfd967caf5fac1f529afd541fbd470ddb54ee"


def set_seed(seed: int):
    random.seed(seed)
    torch.manual_seed(seed)
    torch.cuda.manual_seed_all(seed)


def make_embed_fn(io: dict, norm_override: dict | None = None, device="cuda"):
    emb_w = io["embed_weight"].to(device)
    if io.get("embed_has_norm") and io.get("embed_norm_weight") is not None:
        has_norm = True
        norm_w = io["embed_norm_weight"].to(device)
        eps = 1e-6
    elif norm_override is not None:
        has_norm = True
        norm_w = norm_override["weight"].to(device)
        eps = float(norm_override.get("eps", 1e-6))
    else:
        has_norm = False
        norm_w = None
        eps = 1e-6

    def embed_ids(ids: torch.Tensor) -> torch.Tensor:
        e = F.embedding(ids, emb_w)
        if has_norm and norm_w is not None:
            ef = e.float()
            y = ef * torch.rsqrt(ef.pow(2).mean(-1, keepdim=True) + eps)
            e = (norm_w.float() * y).to(emb_w.dtype)
        return e

    return embed_ids, emb_w, norm_w


def build_train_windows(items: list[dict], block_size: int = 8, max_prefix_anchors: int = 16):
    """All stride-1 generated-tail anchors + up to max_prefix_anchors evenly spaced prefix anchors per seq."""
    windows = []
    n_gen, n_pre = 0, 0
    for si, item in enumerate(items):
        seq_len = int(item["ids"].shape[0])
        pl = int(item["prompt_len"])
        max_anchor = seq_len - block_size
        if max_anchor < 0:
            continue
        gen_start = max(0, pl - 1)
        gen_anchors = list(range(gen_start, max_anchor + 1))
        for a in gen_anchors:
            windows.append((si, a, True))
        n_gen += len(gen_anchors)

        pre_end = min(gen_start - 1, max_anchor)
        if pre_end >= 0 and max_prefix_anchors > 0:
            cand = list(range(0, pre_end + 1))
            if len(cand) <= max_prefix_anchors:
                chosen = cand
            else:
                step = (len(cand) - 1) / max(1, max_prefix_anchors - 1)
                chosen = sorted({cand[round(i * step)] for i in range(max_prefix_anchors)})
            for a in chosen:
                windows.append((si, a, False))
            n_pre += len(chosen)
    return windows, dict(total=len(windows), gen_tail=n_gen, prefix=n_pre)


def collate_windows(items_gpu: list[dict], batch: list[tuple], block_size: int, embed_ids, device="cuda"):
    nd = block_size - 1
    B = len(batch)
    L_max = max(a + 1 for _, a, _ in batch)
    H_taps = items_gpu[0]["taps"].shape[-1]
    ctx_feats = torch.zeros((B, L_max, H_taps), device=device, dtype=torch.bfloat16)
    ctx_lens = torch.empty((B,), device=device, dtype=torch.long)
    block_starts = torch.empty((B,), device=device, dtype=torch.long)
    anchor_ids = torch.empty((B,), device=device, dtype=torch.long)
    gt_ids = torch.empty((B, nd), device=device, dtype=torch.long)

    for b, (si, a, _is_gen) in enumerate(batch):
        it = items_gpu[si]
        ctx_feats[b, : a + 1] = it["taps"][: a + 1]
        ctx_lens[b] = a + 1
        block_starts[b] = a
        anchor_ids[b] = it["ids"][a]
        gt_ids[b] = it["ids"][a + 1 : a + 1 + nd]

    with torch.no_grad():
        anchor_embs = embed_ids(anchor_ids)
    return ctx_feats, ctx_lens, block_starts, anchor_ids, anchor_embs, gt_ids


def eval_detailed(draft_model, lm_head_w, embed_ids, mask_emb, items_gpu, block_size=8, stride=7, use_selector=True, batch_size=64, compute_nll=False):
    draft_model.eval()
    nd = block_size - 1
    per_seq = []
    all_accepts = []
    pos_hits_total = [0] * nd
    pos1_raw_total = 0
    n_blocks_total = 0
    nll_sum = torch.zeros((nd,), device="cuda", dtype=torch.float64)

    with torch.no_grad():
        for si, item in enumerate(items_gpu):
            ids = item["ids"]
            taps = item["taps"]
            pl = int(item["prompt_len"])
            seq_len = int(ids.shape[0])
            anchors = list(range(pl - 1, seq_len - block_size + 1, stride))
            if not anchors:
                continue

            seq_accepts = []
            seq_pos_hits = [0] * nd
            seq_p1_raw = 0
            for s_idx in range(0, len(anchors), batch_size):
                sub = anchors[s_idx : s_idx + batch_size]
                B = len(sub)
                L_max = max(a + 1 for a in sub)
                ctx_feats = torch.zeros((B, L_max, taps.shape[-1]), device="cuda", dtype=torch.bfloat16)
                ctx_lens = torch.tensor([a + 1 for a in sub], device="cuda", dtype=torch.long)
                block_starts = torch.tensor(sub, device="cuda", dtype=torch.long)
                anchor_ids = torch.stack([ids[a] for a in sub])
                gt = torch.stack([ids[a + 1 : a + 1 + nd] for a in sub])
                anchor_embs = embed_ids(anchor_ids)
                for b, a in enumerate(sub):
                    ctx_feats[b, : a + 1] = taps[: a + 1]

                with torch.autocast("cuda", dtype=torch.bfloat16):
                    hid = draft_model.forward_blocks(ctx_feats, ctx_lens, block_starts, anchor_embs, mask_emb)
                logits = F.linear(hid.to(lm_head_w.dtype), lm_head_w).float()
                if compute_nll:
                    ce = F.cross_entropy(logits.reshape(-1, logits.shape[-1]), gt.reshape(-1), reduction="none").view(B, nd)
                    nll_sum += ce.double().sum(dim=0)
                raw_picks = logits.argmax(dim=-1)
                if use_selector:
                    sel_dtype = draft_model.candidate_selector.hidden_projection.weight.dtype
                    sel_picks = draft_model.candidate_selector.select_greedy(
                        hid.to(sel_dtype), logits, anchor_ids, top_k=draft_model.top_k, cap=draft_model.cap
                    )
                else:
                    sel_picks = raw_picks

                raw_eq0 = (raw_picks[:, 0] == gt[:, 0]).tolist()
                sel_eq = (sel_picks == gt).tolist()
                for b in range(B):
                    if raw_eq0[b]:
                        seq_p1_raw += 1
                    acc = 0
                    for k in range(nd):
                        if sel_eq[b][k]:
                            seq_pos_hits[k] += 1
                            acc += 1
                        else:
                            break
                    seq_accepts.append(1 + acc)

            nb = len(seq_accepts)
            n_blocks_total += nb
            pos1_raw_total += seq_p1_raw
            for k in range(nd):
                pos_hits_total[k] += seq_pos_hits[k]
            all_accepts.extend(seq_accepts)
            per_seq.append(dict(
                seq_idx=si,
                n_blocks=nb,
                sum_accepted=sum(seq_accepts),
                mean_accepted=statistics.mean(seq_accepts),
                pos1_raw_hits=seq_p1_raw,
                prefix_hits=seq_pos_hits,
                block_accepts=seq_accepts,
            ))

    res = dict(
        n_seqs=len(per_seq),
        n_blocks=n_blocks_total,
        mean_accepted=statistics.mean(all_accepts) if all_accepts else 0.0,
        pos1_raw_match=pos1_raw_total / n_blocks_total if n_blocks_total else 0.0,
        prefix_hit_rate=[h / n_blocks_total if n_blocks_total else 0.0 for h in pos_hits_total],
        per_seq=per_seq,
    )
    if compute_nll and n_blocks_total > 0:
        nll_pos = (nll_sum / n_blocks_total).tolist()
        res["pos_nll"] = nll_pos
        res["mean_nll"] = statistics.mean(nll_pos)
    return res


def configure_trainable(draft: D2.DFlash2DraftModel, scope: str):
    """Freeze everything first, then unfreeze requested scope and promote trainable params to FP32."""
    for p in draft.parameters():
        p.requires_grad_(False)

    trainable_modules = []
    if scope == "fc_only":
        trainable_modules = [draft.fc, draft.hidden_norm]
    elif scope == "full":
        trainable_modules = [draft.fc, draft.hidden_norm, draft.layers, draft.norm]
    elif scope == "full_sel":
        trainable_modules = [draft.fc, draft.hidden_norm, draft.layers, draft.norm, draft.candidate_selector.hidden_projection]
    else:
        raise ValueError(f"Unknown scope: {scope}")

    named_train = {}
    for mod in trainable_modules:
        mod.float()
        for p in mod.parameters():
            p.requires_grad_(True)
    for name, p in draft.named_parameters():
        if p.requires_grad:
            named_train[name] = p

    n_params = sum(p.numel() for p in named_train.values())
    return named_train, n_params


def make_pos_weights(nd: int, alpha: float, device="cuda") -> torch.Tensor:
    if alpha == 0.0:
        return torch.ones((nd,), device=device, dtype=torch.float32)
    w = torch.tensor([math.exp(-alpha * i) for i in range(nd)], device=device, dtype=torch.float32)
    return w / w.mean()


def compute_selector_ce(draft: D2.DFlash2DraftModel, hid: torch.Tensor, logits: torch.Tensor, anchor_ids: torch.Tensor, gt_ids: torch.Tensor, pos_w: torch.Tensor):
    """Teacher-forced top-K candidate selector CE loss, guaranteeing gt is inside candidate set."""
    B, nd, _ = hid.shape
    K = draft.top_k
    with torch.no_grad():
        top_v, top_i = torch.topk(logits.detach().float(), k=K, dim=-1)  # (B, nd, K)
        in_top = (top_i == gt_ids.unsqueeze(-1)).any(dim=-1)  # (B, nd)
        gt_logits = logits.detach().float().gather(-1, gt_ids.unsqueeze(-1)).squeeze(-1)  # (B, nd)
        cand_ids = top_i.clone()
        cand_logits = top_v.clone()
        miss = ~in_top
        if miss.any():
            cand_ids[miss, -1] = gt_ids[miss]
            cand_logits[miss, -1] = gt_logits[miss]
        target_idx = (cand_ids == gt_ids.unsqueeze(-1)).float().argmax(dim=-1)  # (B, nd)
        prev_ids = torch.cat([anchor_ids.unsqueeze(1), gt_ids[:, :-1]], dim=1)  # (B, nd)

    scores = draft.candidate_selector.score_candidates(hid.float(), cand_ids, cand_logits, prev_ids, cap=draft.cap)
    loss_tok = F.cross_entropy(scores.reshape(-1, K), target_idx.reshape(-1), reduction="none").view(B, nd)
    miss_frac = miss.float().mean().item()
    return (loss_tok * pos_w.view(1, nd)).mean(), miss_frac


def snapshot_trainable_cpu(named_train: dict) -> dict:
    return {k: v.detach().cpu().clone() for k, v in named_train.items()}


def restore_trainable(named_train: dict, snap: dict):
    with torch.no_grad():
        for k, v in named_train.items():
            v.copy_(snap[k].to(device=v.device, dtype=v.dtype))


def save_winner_checkpoint(draft: D2.DFlash2DraftModel, out_dir: pathlib.Path, orig_cfg: dict, orig_dtypes: dict, taps: list[int], mode: str, arm_name: str, meta: dict):
    out_dir.mkdir(parents=True, exist_ok=True)
    sd_out = {}
    for k, v in draft.state_dict().items():
        sd_out[k] = v.detach().cpu().to(orig_dtypes[k]).contiguous()
    assert set(sd_out.keys()) == set(orig_dtypes.keys()), "State dict key mismatch!"
    st_path = out_dir / "model.safetensors"
    save_file(sd_out, str(st_path), metadata={"format": "pt"})
    sha = hashlib.sha256(st_path.read_bytes()).hexdigest()
    (out_dir / "model.safetensors.sha256").write_text(sha + "\n")

    cfg_new = copy.deepcopy(orig_cfg)
    cfg_new["dflash_config"]["target_layer_ids"] = list(taps)
    cfg_new["dflash_config"]["num_target_layers"] = 36
    cfg_new["dflash_config"]["r2_tap_mode"] = mode
    cfg_new["dflash_config"]["source_arm"] = arm_name
    cfg_new["dflash_config"]["base_revision"] = "incoai/Inkling-2-Mini-DFlash2@4f9088e"
    cfg_bytes = (json.dumps(cfg_new, indent=2, sort_keys=True) + "\n").encode()
    (out_dir / "config.json").write_bytes(cfg_bytes)
    (out_dir / "winner_meta.json").write_text(json.dumps(dict(arm=arm_name, safetensors_sha256=sha, n_bytes=st_path.stat().st_size, **meta), indent=2, sort_keys=True) + "\n")
    return sha, st_path.stat().st_size


def strip_per_seq_blocks(res: dict) -> dict:
    """Keep compact per_seq stats (drop raw block_accepts only? No, keep block_accepts too—24*42=1000 ints is tiny!)."""
    return res


def run_arm(arm: dict, root: pathlib.Path, orig_cfg: dict, orig_dtypes: dict, lm_head_w, embed_ids, mask_emb, train_gpu, dev_gpu, test_gpu, train_windows, block_size=8, bs=32):
    t_arm = time.monotonic()
    name = arm["name"]
    print(f"\n=== ARM: {name} ===", flush=True)
    set_seed(arm["seed"])
    draft = D2.DFlash2DraftModel.from_pretrained_dir(str(root / DF2_DIR), device="cuda")

    if arm["scope"] == "none":
        dev_s7 = eval_detailed(draft, lm_head_w, embed_ids, mask_emb, dev_gpu, block_size=block_size, stride=7, use_selector=True, compute_nll=True)
        dev_s1 = eval_detailed(draft, lm_head_w, embed_ids, mask_emb, dev_gpu, block_size=block_size, stride=1, use_selector=True, compute_nll=True)
        test_s7_sel = eval_detailed(draft, lm_head_w, embed_ids, mask_emb, test_gpu, block_size=block_size, stride=7, use_selector=True, compute_nll=True)
        test_s7_raw = eval_detailed(draft, lm_head_w, embed_ids, mask_emb, test_gpu, block_size=block_size, stride=7, use_selector=False)
        test_s1_sel = eval_detailed(draft, lm_head_w, embed_ids, mask_emb, test_gpu, block_size=block_size, stride=1, use_selector=True, compute_nll=True)
        test_s1_raw = eval_detailed(draft, lm_head_w, embed_ids, mask_emb, test_gpu, block_size=block_size, stride=1, use_selector=False)
        print(f"  {name} dev s7={dev_s7['mean_accepted']:.4f} s1={dev_s1['mean_accepted']:.4f} nll={dev_s1['mean_nll']:.4f} | test s7 sel={test_s7_sel['mean_accepted']:.4f} raw={test_s7_raw['mean_accepted']:.4f} s1 sel={test_s1_sel['mean_accepted']:.4f} raw={test_s1_raw['mean_accepted']:.4f} nll={test_s1_sel['mean_nll']:.4f}", flush=True)
        out = dict(
            config=arm,
            trainable_params=0,
            best_epoch=0,
            dev_history=[dict(epoch=0, s7=dev_s7["mean_accepted"], s1=dev_s1["mean_accepted"], s1_nll=dev_s1["mean_nll"], p1_raw=dev_s7["pos1_raw_match"])],
            test=dict(stride7_sel=test_s7_sel, stride7_raw=test_s7_raw, stride1_sel=test_s1_sel, stride1_raw=test_s1_raw),
            dev_best=dict(stride7_sel=dev_s7, stride1_sel=dev_s1),
            elapsed_s=time.monotonic() - t_arm,
        )
        del draft
        gc.collect()
        torch.cuda.empty_cache()
        return out, None

    named_train, n_params = configure_trainable(draft, arm["scope"])
    init_snap = snapshot_trainable_cpu(named_train)
    nd = block_size - 1
    pos_w = make_pos_weights(nd, arm["alpha"], device="cuda")
    use_sel_loss = arm.get("sel_loss_weight", 0.0) > 0.0
    sel_w = float(arm.get("sel_loss_weight", 0.0))

    opt = torch.optim.AdamW(list(named_train.values()), lr=arm["lr"], betas=(0.9, 0.95), weight_decay=arm["wd"])
    steps_per_ep = math.ceil(len(train_windows) / bs)
    total_steps = steps_per_ep * arm["epochs"]
    warmup_steps = max(1, int(round(0.10 * total_steps)))

    def lr_at(step: int) -> float:
        if step < warmup_steps:
            return arm["lr"] * (step + 1) / warmup_steps
        prog = (step - warmup_steps) / max(1, total_steps - warmup_steps)
        return arm["lr"] * (0.1 + 0.9 * 0.5 * (1.0 + math.cos(math.pi * min(1.0, prog))))

    # Epoch 0 dev check only for tracking
    best_score = (-1.0, -1.0)
    best_epoch = 0
    best_snap = snapshot_trainable_cpu(named_train)
    dev_history = []
    train_log = []

    step = 0
    rng = random.Random(arm["seed"])
    for ep in range(1, arm["epochs"] + 1):
        draft.train()
        order = list(train_windows)
        rng.shuffle(order)
        ep_ce, ep_sel, ep_miss, ep_gnorm, n_batches = 0.0, 0.0, 0.0, 0.0, 0
        t_ep = time.monotonic()

        for s_idx in range(0, len(order), bs):
            batch = order[s_idx : s_idx + bs]
            lr_now = lr_at(step)
            for pg in opt.param_groups:
                pg["lr"] = lr_now

            ctx_feats, ctx_lens, block_starts, anchor_ids, anchor_embs, gt_ids = collate_windows(
                train_gpu, batch, block_size, embed_ids, device="cuda"
            )
            opt.zero_grad(set_to_none=True)
            with torch.autocast("cuda", dtype=torch.bfloat16):
                hid = draft.forward_blocks(ctx_feats, ctx_lens, block_starts, anchor_embs, mask_emb)
                logits = F.linear(hid.to(lm_head_w.dtype), lm_head_w)
            logits_f = logits.float()
            ce_tok = F.cross_entropy(logits_f.reshape(-1, logits_f.shape[-1]), gt_ids.reshape(-1), reduction="none").view(len(batch), nd)
            ce_loss = (ce_tok * pos_w.view(1, nd)).mean()
            loss = ce_loss
            sel_val = 0.0
            miss_val = 0.0
            if use_sel_loss:
                sel_loss, miss_val = compute_selector_ce(draft, hid, logits_f, anchor_ids, gt_ids, pos_w)
                loss = loss + sel_w * sel_loss
                sel_val = sel_loss.item()

            loss.backward()
            gnorm = torch.nn.utils.clip_grad_norm_(list(named_train.values()), 1.0).item()
            opt.step()

            ep_ce += ce_loss.item()
            ep_sel += sel_val
            ep_miss += miss_val
            ep_gnorm += gnorm
            n_batches += 1
            step += 1

        # Measure weight movement relative to init
        with torch.no_grad():
            delta_sq = sum((v.detach().cpu() - init_snap[k]).float().pow(2).sum().item() for k, v in named_train.items())
            delta_l2 = math.sqrt(delta_sq)

        dev_s7 = eval_detailed(draft, lm_head_w, embed_ids, mask_emb, dev_gpu, block_size=block_size, stride=7, use_selector=True, compute_nll=True)
        dev_s1 = eval_detailed(draft, lm_head_w, embed_ids, mask_emb, dev_gpu, block_size=block_size, stride=1, use_selector=True, compute_nll=True)
        t_rec = dict(
            epoch=ep,
            steps=step,
            ce_loss=ep_ce / n_batches,
            sel_loss=ep_sel / n_batches,
            sel_miss_frac=ep_miss / n_batches,
            mean_grad_norm=ep_gnorm / n_batches,
            param_delta_l2=delta_l2,
            epoch_s=time.monotonic() - t_ep,
        )
        d_rec = dict(epoch=ep, s7=dev_s7["mean_accepted"], s1=dev_s1["mean_accepted"], s1_nll=dev_s1["mean_nll"], p1_raw=dev_s7["pos1_raw_match"])
        train_log.append(t_rec)
        dev_history.append(d_rec)
        print(f"  ep{ep}: ce={t_rec['ce_loss']:.4f} sel={t_rec['sel_loss']:.4f} gn={t_rec['mean_grad_norm']:.3f} dL2={delta_l2:.4f} ({t_rec['epoch_s']:.1f}s) | dev s7={d_rec['s7']:.4f} s1={d_rec['s1']:.4f} nll={d_rec['s1_nll']:.4f}", flush=True)

        score = (dev_s7["mean_accepted"], dev_s1["mean_accepted"])
        if score > best_score:
            best_score = score
            best_epoch = ep
            best_snap = snapshot_trainable_cpu(named_train)

    # Restore best epoch and evaluate thoroughly on dev & test
    restore_trainable(named_train, best_snap)
    dev_s7_best = eval_detailed(draft, lm_head_w, embed_ids, mask_emb, dev_gpu, block_size=block_size, stride=7, use_selector=True, compute_nll=True)
    dev_s1_best = eval_detailed(draft, lm_head_w, embed_ids, mask_emb, dev_gpu, block_size=block_size, stride=1, use_selector=True, compute_nll=True)
    test_s7_sel = eval_detailed(draft, lm_head_w, embed_ids, mask_emb, test_gpu, block_size=block_size, stride=7, use_selector=True, compute_nll=True)
    test_s7_raw = eval_detailed(draft, lm_head_w, embed_ids, mask_emb, test_gpu, block_size=block_size, stride=7, use_selector=False)
    test_s1_sel = eval_detailed(draft, lm_head_w, embed_ids, mask_emb, test_gpu, block_size=block_size, stride=1, use_selector=True, compute_nll=True)
    test_s1_raw = eval_detailed(draft, lm_head_w, embed_ids, mask_emb, test_gpu, block_size=block_size, stride=1, use_selector=False)
    print(f"  BEST {name} (ep{best_epoch}) dev s7={dev_s7_best['mean_accepted']:.4f} s1={dev_s1_best['mean_accepted']:.4f} | test s7 sel={test_s7_sel['mean_accepted']:.4f} raw={test_s7_raw['mean_accepted']:.4f} s1 sel={test_s1_sel['mean_accepted']:.4f} raw={test_s1_raw['mean_accepted']:.4f} nll={test_s1_sel['mean_nll']:.4f}", flush=True)

    out = dict(
        config=arm,
        trainable_params=n_params,
        best_epoch=best_epoch,
        train_log=train_log,
        dev_history=dev_history,
        dev_best=dict(stride7_sel=dev_s7_best, stride1_sel=dev_s1_best),
        test=dict(stride7_sel=test_s7_sel, stride7_raw=test_s7_raw, stride1_sel=test_s1_sel, stride1_raw=test_s1_raw),
        elapsed_s=time.monotonic() - t_arm,
    )
    del draft, opt, init_snap
    gc.collect()
    torch.cuda.empty_cache()
    return out, best_snap


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch-size", type=int, default=32)
    ap.add_argument("--max-prefix-anchors", type=int, default=16)
    ap.add_argument("--drive-dir", type=str, default="/content/drive/MyDrive/colab-lab/qwen4/runs/inkling2/ib-20261223134719-3fffbd/d2")
    args = ap.parse_args()

    t0 = time.monotonic()
    root = pathlib.Path(__file__).resolve().parent
    d2_dir = root / "d2"
    df2_path = root / DF2_DIR / "model.safetensors"
    got_sha = hashlib.sha256(df2_path.read_bytes()).hexdigest()
    assert got_sha == DF2_SHA, f"DFlash2 SHA mismatch: {got_sha}"
    orig_cfg = json.loads((root / DF2_DIR / "config.json").read_text())
    orig_sd = load_file(str(df2_path), device="cpu")
    orig_dtypes = {k: v.dtype for k, v in orig_sd.items()}
    del orig_sd
    print(f"ORIG_DF2_OK sha={got_sha} keys={len(orig_dtypes)}", flush=True)

    # Load offline target IO & verify mask_emb match (including Inkling2LoopNormedEmbedding.embed_norm!)
    io = torch.load(d2_dir / "d2_target_io.pt", map_location="cpu")
    norm_override = torch.load(d2_dir / "d2_embed_norm.pt", map_location="cpu") if (d2_dir / "d2_embed_norm.pt").exists() else None
    lm_head_w_cpu = io["lm_head_weight"]
    embed_ids, _emb_w, _norm_w = make_embed_fn(io, norm_override=norm_override, device="cuda")
    lm_head_w = lm_head_w_cpu.to("cuda")
    mask_token_id = int(orig_cfg["dflash_config"]["mask_token_id"])
    mask_emb_saved = io["mask_emb"].to("cuda")
    mask_emb_calc = embed_ids(torch.tensor([mask_token_id], device="cuda", dtype=torch.long))[0]
    mask_diff = (mask_emb_calc.float() - mask_emb_saved.float()).abs().max().item()
    print(f"MASK_EMB_CHECK embed_has_norm={io['embed_has_norm']} used_norm_override={norm_override is not None} max_abs_diff={mask_diff:.2e}", flush=True)
    assert mask_diff < 1e-4, f"mask_emb mismatch: {mask_diff}"
    mask_emb = mask_emb_saved

    # Load tap splits directly to GPU (only ~162 MB total!)
    splits = {}
    taps_used, mode_used = None, None
    for s in ("train", "dev", "test"):
        obj = torch.load(d2_dir / f"d2_taps_{s}.pt", map_location="cpu")
        if taps_used is None:
            taps_used = obj["taps"]
            mode_used = obj["mode"]
        else:
            assert obj["taps"] == taps_used and obj["mode"] == mode_used
        splits[s] = [
            dict(ids=it["ids"].to("cuda"), prompt_len=int(it["prompt_len"]), taps=it["taps"].to("cuda"))
            for it in obj["items"]
        ]
        print(f"LOADED split={s} seqs={len(splits[s])} taps={taps_used} mode={mode_used}", flush=True)

    block_size = int(orig_cfg["dflash_config"]["block_size"])
    train_windows, win_stats = build_train_windows(splits["train"], block_size=block_size, max_prefix_anchors=args.max_prefix_anchors)
    print(f"TRAIN_WINDOWS {win_stats} bs={args.batch_size}", flush=True)

    arms = [
        dict(name="d2_zs", scope="none", alpha=0.0, lr=0.0, wd=0.0, epochs=0, seed=4090),
        dict(name="d2_fc_only_dpace", scope="fc_only", alpha=0.35, lr=2e-4, wd=0.01, epochs=3, seed=4090),
        dict(name="d2_full_uniform", scope="full", alpha=0.0, lr=3e-5, wd=0.01, epochs=2, seed=4090),
        dict(name="d2_full_dpace", scope="full", alpha=0.35, lr=3e-5, wd=0.01, epochs=2, seed=4090),
        dict(name="d2_full_dpace_sel", scope="full_sel", alpha=0.35, lr=3e-5, wd=0.01, epochs=2, seed=4090, sel_loss_weight=0.25),
        dict(name="d2_full_dpace_s4091", scope="full", alpha=0.35, lr=3e-5, wd=0.01, epochs=2, seed=4091),
    ]

    results = {}
    snaps = {}
    for arm in arms:
        res, snap = run_arm(
            arm, root, orig_cfg, orig_dtypes, lm_head_w, embed_ids, mask_emb,
            splits["train"], splits["dev"], splits["test"], train_windows,
            block_size=block_size, bs=args.batch_size,
        )
        results[arm["name"]] = res
        if snap is not None:
            snaps[arm["name"]] = snap

    # Verify d2_zs matches Phase 1 test baseline
    zs_test_s7 = results["d2_zs"]["test"]["stride7_sel"]["mean_accepted"]
    print(f"\nZS_CHECK test_s7_sel={zs_test_s7:.6f} (Phase 1 was 3.891667)", flush=True)

    # Select winner strictly on dev!
    zs_dev_score = (
        results["d2_zs"]["dev_best"]["stride7_sel"]["mean_accepted"],
        results["d2_zs"]["dev_best"]["stride1_sel"]["mean_accepted"],
    )
    trained_names = [a["name"] for a in arms if a["scope"] != "none"]
    winner_name = max(
        trained_names,
        key=lambda n: (
            results[n]["dev_best"]["stride7_sel"]["mean_accepted"],
            results[n]["dev_best"]["stride1_sel"]["mean_accepted"],
        ),
    )
    winner_dev_score = (
        results[winner_name]["dev_best"]["stride7_sel"]["mean_accepted"],
        results[winner_name]["dev_best"]["stride1_sel"]["mean_accepted"],
    )
    beats_zs_dev = winner_dev_score > zs_dev_score
    print(f"WINNER_BY_DEV={winner_name} dev_score={winner_dev_score} vs zs_dev={zs_dev_score} beats_zs={beats_zs_dev}", flush=True)

    winner_info = dict(name=winner_name, dev_score=list(winner_dev_score), zs_dev_score=list(zs_dev_score), beats_zs_dev=beats_zs_dev)
    if beats_zs_dev:
        w_arm = next(a for a in arms if a["name"] == winner_name)
        draft_w = D2.DFlash2DraftModel.from_pretrained_dir(str(root / DF2_DIR), device="cpu")
        named_w, _ = configure_trainable(draft_w, w_arm["scope"])
        restore_trainable(named_w, snaps[winner_name])
        out_dir = d2_dir / "r2_dflash2_winner"
        sha, nbytes = save_winner_checkpoint(
            draft_w, out_dir, orig_cfg, orig_dtypes, taps_used, mode_used, winner_name,
            meta=dict(
                best_epoch=results[winner_name]["best_epoch"],
                dev_s7_sel=winner_dev_score[0],
                dev_s1_sel=winner_dev_score[1],
                test_s7_sel=results[winner_name]["test"]["stride7_sel"]["mean_accepted"],
                test_s1_sel=results[winner_name]["test"]["stride1_sel"]["mean_accepted"],
            ),
        )
        winner_info["saved_sha256"] = sha
        winner_info["saved_bytes"] = nbytes
        print(f"SAVED_WINNER {out_dir} sha={sha} bytes={nbytes}", flush=True)

    summary = dict(
        df2_sha=got_sha,
        taps=taps_used,
        mode=mode_used,
        block_size=block_size,
        batch_size=args.batch_size,
        mask_emb_max_abs_diff=mask_diff,
        train_windows=win_stats,
        winner=winner_info,
        arms=results,
        elapsed_s=time.monotonic() - t0,
        peak_alloc_GiB=torch.cuda.max_memory_allocated() / 2**30,
    )
    out_bytes = (json.dumps(summary, indent=2, sort_keys=True) + "\n").encode()
    res_path = d2_dir / "d2_phase2_results.json"
    res_path.write_bytes(out_bytes)
    res_sha = hashlib.sha256(out_bytes).hexdigest()
    (d2_dir / "d2_phase2_results.json.sha256").write_text(res_sha + "\n")

    # Mirror results + winner checkpoint to Drive if mounted
    drv = pathlib.Path(args.drive_dir)
    if drv.exists():
        import shutil
        shutil.copy2(res_path, drv / res_path.name)
        shutil.copy2(d2_dir / "d2_phase2_results.json.sha256", drv / "d2_phase2_results.json.sha256")
        if beats_zs_dev:
            drv_w = drv / "r2_dflash2_winner"
            drv_w.mkdir(parents=True, exist_ok=True)
            for f in (d2_dir / "r2_dflash2_winner").iterdir():
                shutil.copy2(f, drv_w / f.name)
        print(f"MIRRORED_TO_DRIVE {drv}", flush=True)

    print(f"D2_PHASE2_DONE {res_sha} elapsed_s={summary['elapsed_s']:.1f} peak_GiB={summary['peak_alloc_GiB']:.2f}", flush=True)


if __name__ == "__main__":
    main()

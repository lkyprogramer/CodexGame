#!/usr/bin/env python3
"""Direction 2 OOD Generalization Check & Minimal-Adapter (fc_only_sel) Test.

Answers two critical scientific questions:
1. True Out-Of-Template OOD: Does r2_dflash2_winner generalize to 16 completely unseen
   real-world prompts (max_new=64, zero template overlap with build_diverse_prompts)?
2. Minimal Adapter Hypothesis: Does fc_only + selector (21.8M params) generalize even
   better than full backbone + selector (392.1M params) when trained on only 64 seqs?
"""
import gc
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
import torch.nn.functional as F
from safetensors.torch import load_file

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import lpw_model as L
import g3_train as T
import d2_dflash2_model as D2
import d2_verify_and_extract as V
import d2_train_and_eval_v2 as TR

OOD_PROMPTS = [
    # Completely unseen formats/domains: Dockerfile, YAML/K8s, Bash, C++, Go, Markdown, prose, ZH, math
    "FROM ubuntu:24.04\nRUN apt-get update && apt-get install -y --no-install-recommends ",
    "apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: metrics-collector\nspec:\n  replicas: 3\n",
    "#!/usr/bin/env bash\nset -euo pipefail\nLOG_DIR=\"${1:-/var/log/app}\"\nfind \"$LOG_DIR\" -type f -name '*.log' -mtime +7 ",
    "#include <vector>\n#include <algorithm>\ndouble compute_median(std::vector<double> values) {\n    if (values.empty()) return 0.0;\n",
    "package main\n\nimport (\n\t\"context\"\n\t\"fmt\"\n\t\"time\"\n)\n\nfunc runWithTimeout(ctx context.Context, d time.Duration) error {\n",
    "## Quarterly Engineering Postmortem\n\nOn Tuesday morning at 04:12 UTC, the primary read replica experienced elevated replication lag because ",
    "Dear Hiring Committee,\n\nI am writing to express my strong interest in the Staff Systems Engineer position. Over the past seven years, I have ",
    "Lemma: Let G be a finite connected graph in which every vertex has even degree. Then G contains an Eulerian circuit. Proof: ",
    "In 1969, the Apollo 11 lunar module Eagle descended toward the Sea of Tranquility. With only seconds of hover fuel remaining, ",
    "Recipe for classic Sichuan Mapo Tofu:\nIngredients: 400g soft tofu, 100g minced pork, 2 tbsp Pixian doubanjiang, ",
    "如果一个分布式数据库在网络分区期间优先保证强一致性（CP），那么少数派分区在面对写请求时必须做出如下处理：",
    "清晨五点的港口刚刚退潮，渔船排成整齐的一列靠在湿漉漉的石阶旁。远处的灯塔缓缓旋转，把微弱的橘色光束扫过",
    "关于量子纠错码中的表面码（Surface Code），它之所以成为目前超导量子比特最主流的容错方案，主要因为",
    "Q: Why does increasing batch size sometimes change floating-point results in mixture-of-experts models even when samples are strictly independent?\nA:",
    "CREATE TABLE ledger_entries (\n    id BIGSERIAL PRIMARY KEY,\n    account_id BIGINT NOT NULL,\n    amount_cents BIGINT NOT NULL,\n",
    "The café smelled faintly of roasted hazelnuts and rain-soaked wool. Elena folded the newspaper twice before looking up at the clock above the bar. ",
]


def seq_bootstrap_ci(seq_a, seq_b, n_boot=10000, seed=4090):
    n = len(seq_a)
    def ratio(ps, idxs):
        num = sum(ps[i]["sum_accepted"] for i in idxs)
        den = sum(ps[i]["n_blocks"] for i in idxs)
        return num / den if den else 0.0
    all_idx = list(range(n))
    pt = ratio(seq_a, all_idx) - ratio(seq_b, all_idx)
    rng = random.Random(seed)
    diffs = sorted(ratio(seq_a, [rng.randrange(n) for _ in range(n)]) - ratio(seq_b, [rng.randrange(n) for _ in range(n)]) for _ in range(n_boot))
    return pt, diffs[int(0.025 * n_boot)], diffs[int(0.975 * n_boot)]


def configure_fc_sel(draft):
    for p in draft.parameters():
        p.requires_grad_(False)
    named = {}
    for mod in (draft.fc, draft.hidden_norm, draft.candidate_selector.hidden_projection):
        mod.float()
        for p in mod.parameters():
            p.requires_grad_(True)
    for k, p in draft.named_parameters():
        if p.requires_grad:
            named[k] = p
    return named, sum(p.numel() for p in named.values())


def main():
    t0 = time.monotonic()
    root = pathlib.Path(__file__).resolve().parent
    d2_dir = root / "d2"
    orig_cfg = json.loads((root / TR.DF2_DIR / "config.json").read_text())
    taps = [5, 17, 29, 36]
    block_size = 8
    nd = 7

    # 1. Generate 16 strictly out-of-template rollouts (max_new=64) from M + B_c32_kl R2
    tok = tokenizers.Tokenizer.from_file(str(root / "models/B/tokenizer.json"))
    print("=== Extracting OOD rollouts (n=16, max_new=64) from M + B_c32_kl R2 ===", flush=True)
    mM = L.load_text_model(str(root / "models/M"), passes=2).eval()
    namedM = T.attach_scope(mM, "ctrl_all")
    sd_c32 = load_file(str(root / "g3_out/g3b_ctrl_c32_kl_best_delta.safetensors"), device="cpu")
    with torch.no_grad():
        for k, param in namedM.items():
            param.copy_(sd_c32[k].to(device=param.device, dtype=param.dtype))
    mM.config.loop_num_passes = 2
    ood_seqs, ood_plens = V.generate_greedy_rollouts(mM, tok, OOD_PROMPTS, max_new_tokens=64, batch_size=16)
    ood_items_cpu = V.extract_taps_and_targets(mM, ood_seqs, ood_plens, taps, mode="pre", batch_size=8)
    # Also free 19.5 GB target model immediately!
    del mM, namedM, sd_c32
    gc.collect()
    torch.cuda.empty_cache()
    print(f"OOD extracted ({len(ood_items_cpu)} seqs, mean_len={statistics.mean(len(x['ids']) for x in ood_items_cpu):.1f})", flush=True)

    # Load offline IO + train/dev/test splits
    io = torch.load(d2_dir / "d2_target_io.pt", map_location="cpu")
    norm_ov = torch.load(d2_dir / "d2_embed_norm.pt", map_location="cpu")
    embed_ids, _, _ = TR.make_embed_fn(io, norm_override=norm_ov, device="cuda")
    lm_head_w = io["lm_head_weight"].to("cuda")
    mask_emb = io["mask_emb"].to("cuda")

    splits = {}
    for s in ("train", "dev", "test"):
        obj = torch.load(d2_dir / f"d2_taps_{s}.pt", map_location="cpu")
        splits[s] = [dict(ids=it["ids"].to("cuda"), prompt_len=int(it["prompt_len"]), taps=it["taps"].to("cuda")) for it in obj["items"]]
    ood_gpu = [dict(ids=it["ids"].to("cuda"), prompt_len=int(it["prompt_len"]), taps=it["taps"].to("cuda")) for it in ood_items_cpu]

    # 2. Verify exact 120-block match with Phase 1 test baseline
    draft_zs = D2.DFlash2DraftModel.from_pretrained_dir(str(root / TR.DF2_DIR), device="cuda").eval()
    zs_120 = V.eval_draft_acceptance(draft_zs, torch.nn.Linear(2304, lm_head_w.shape[0], bias=False), None, []) if False else None
    # Direct Phase 1 range check
    pos_hits_120, acc_120, nb_120 = [0]*7, [], 0
    with torch.no_grad():
        for it in splits["test"]:
            ids, taps_t, pl = it["ids"], it["taps"], it["prompt_len"]
            anchors = list(range(pl - 1, ids.shape[0] - block_size, 7))
            B = len(anchors)
            L_max = max(a + 1 for a in anchors)
            cf = torch.zeros((B, L_max, taps_t.shape[-1]), device="cuda", dtype=torch.bfloat16)
            for b, a in enumerate(anchors):
                cf[b, :a+1] = taps_t[:a+1]
            aids = torch.stack([ids[a] for a in anchors])
            hid = draft_zs.forward_blocks(cf, torch.tensor([a+1 for a in anchors], device="cuda"), torch.tensor(anchors, device="cuda"), embed_ids(aids), mask_emb)
            logits = F.linear(hid.to(lm_head_w.dtype), lm_head_w).float()
            sel = draft_zs.candidate_selector.select_greedy(hid, logits, aids, top_k=draft_zs.top_k, cap=draft_zs.cap)
            for b, a in enumerate(anchors):
                gt = ids[a+1:a+1+nd]
                acc = 0
                for k in range(nd):
                    if sel[b, k] == gt[k]:
                        pos_hits_120[k] += 1; acc += 1
                    else:
                        break
                acc_120.append(1 + acc); nb_120 += 1
    print(f"PHASE1_120_MATCH n_blocks={nb_120} mean_accepted={statistics.mean(acc_120):.6f} (Phase 1 was 3.891667)", flush=True)

    # 3. Train minimal adapter arm: d2_fc_only_dpace_sel (21.8M params, lr=2e-4, 3 ep, sel_w=0.25)
    print("\n=== Training minimal adapter: d2_fc_only_dpace_sel (seed=4090) ===", flush=True)
    TR.set_seed(4090)
    train_windows, _ = TR.build_train_windows(splits["train"], block_size=block_size, max_prefix_anchors=16)
    draft_fcsel = D2.DFlash2DraftModel.from_pretrained_dir(str(root / TR.DF2_DIR), device="cuda")
    named_train, n_params = configure_fc_sel(draft_fcsel)
    pos_w = TR.make_pos_weights(nd, 0.35, device="cuda")
    opt = torch.optim.AdamW(list(named_train.values()), lr=2e-4, betas=(0.9, 0.95), weight_decay=0.01)
    bs = 32
    steps_per_ep = math.ceil(len(train_windows) / bs)
    total_steps = steps_per_ep * 3
    warmup = max(1, int(round(0.10 * total_steps)))
    best_dev, best_ep, best_snap = (-1.0, -1.0), 0, TR.snapshot_trainable_cpu(named_train)
    rng = random.Random(4090)
    step = 0
    for ep in range(1, 4):
        draft_fcsel.train()
        order = list(train_windows); rng.shuffle(order)
        ep_ce = ep_sel = nb = 0.0
        for s_idx in range(0, len(order), bs):
            batch = order[s_idx:s_idx+bs]
            lr_now = 2e-4 * (step + 1) / warmup if step < warmup else 2e-4 * (0.1 + 0.9 * 0.5 * (1 + math.cos(math.pi * min(1.0, (step - warmup) / max(1, total_steps - warmup)))))
            for pg in opt.param_groups: pg["lr"] = lr_now
            cf, cl, bpos, aids, aemb, gt = TR.collate_windows(splits["train"], batch, block_size, embed_ids, device="cuda")
            opt.zero_grad(set_to_none=True)
            with torch.autocast("cuda", dtype=torch.bfloat16):
                hid = draft_fcsel.forward_blocks(cf, cl, bpos, aemb, mask_emb)
                logits = F.linear(hid.to(lm_head_w.dtype), lm_head_w)
            lf = logits.float()
            ce = (F.cross_entropy(lf.reshape(-1, lf.shape[-1]), gt.reshape(-1), reduction="none").view(len(batch), nd) * pos_w.view(1, nd)).mean()
            sl, _ = TR.compute_selector_ce(draft_fcsel, hid, lf, aids, gt, pos_w)
            (ce + 0.25 * sl).backward()
            torch.nn.utils.clip_grad_norm_(list(named_train.values()), 1.0)
            opt.step()
            ep_ce += ce.item(); ep_sel += sl.item(); nb += 1; step += 1
        ds7 = TR.eval_detailed(draft_fcsel, lm_head_w, embed_ids, mask_emb, splits["dev"], stride=7, use_selector=True, compute_nll=True)
        ds1 = TR.eval_detailed(draft_fcsel, lm_head_w, embed_ids, mask_emb, splits["dev"], stride=1, use_selector=True, compute_nll=True)
        print(f"  fc_sel ep{ep}: ce={ep_ce/nb:.4f} sel={ep_sel/nb:.4f} | dev s7={ds7['mean_accepted']:.4f} s1={ds1['mean_accepted']:.4f} nll={ds1['mean_nll']:.4f}", flush=True)
        sc = (ds7["mean_accepted"], ds1["mean_accepted"])
        if sc > best_dev:
            best_dev, best_ep, best_snap = sc, ep, TR.snapshot_trainable_cpu(named_train)
    TR.restore_trainable(named_train, best_snap)
    print(f"  BEST fc_only_dpace_sel ep{best_ep} params={n_params:,} dev={best_dev}", flush=True)

    # 4. Load winner checkpoint (d2_full_dpace_sel)
    draft_fullsel = D2.DFlash2DraftModel.from_pretrained_dir(str(d2_dir / "r2_dflash2_winner"), device="cuda").eval()

    # 5. Evaluate ALL 3 models on BOTH test (in-template) and OOD (out-of-template, max_new=64)!
    res = dict(
        phase1_120_match=dict(n_blocks=nb_120, mean_accepted=statistics.mean(acc_120)),
        fc_sel_best_ep=best_ep,
        fc_sel_params=n_params,
        evals={},
        bootstrap={},
    )
    models = [
        ("d2_zs", draft_zs),
        ("d2_fc_only_dpace_sel", draft_fcsel),
        ("d2_full_dpace_sel", draft_fullsel),
    ]
    for mname, mod in models:
        res["evals"][mname] = {}
        for sname, data_gpu in (("dev", splits["dev"]), ("test", splits["test"]), ("ood", ood_gpu)):
            s7_sel = TR.eval_detailed(mod, lm_head_w, embed_ids, mask_emb, data_gpu, stride=7, use_selector=True, compute_nll=True)
            s7_raw = TR.eval_detailed(mod, lm_head_w, embed_ids, mask_emb, data_gpu, stride=7, use_selector=False)
            s1_sel = TR.eval_detailed(mod, lm_head_w, embed_ids, mask_emb, data_gpu, stride=1, use_selector=True, compute_nll=True)
            s1_raw = TR.eval_detailed(mod, lm_head_w, embed_ids, mask_emb, data_gpu, stride=1, use_selector=False)
            res["evals"][mname][sname] = dict(stride7_sel=s7_sel, stride7_raw=s7_raw, stride1_sel=s1_sel, stride1_raw=s1_raw)
            print(f"  [{sname:<4}] {mname:<22}: s7={s7_sel['mean_accepted']:.4f} (raw={s7_raw['mean_accepted']:.4f}) | s1={s1_sel['mean_accepted']:.4f} (raw={s1_raw['mean_accepted']:.4f}) | nll={s1_sel['mean_nll']:.4f}", flush=True)

    # Save fc_only_dpace_sel checkpoint too if it beats full_dpace_sel on OOD!
    fc_ood_s1 = res["evals"]["d2_fc_only_dpace_sel"]["ood"]["stride1_sel"]["mean_accepted"]
    full_ood_s1 = res["evals"]["d2_full_dpace_sel"]["ood"]["stride1_sel"]["mean_accepted"]
    zs_ood_s1 = res["evals"]["d2_zs"]["ood"]["stride1_sel"]["mean_accepted"]
    print(f"\nOOD SUMMARY (s1_sel): zs={zs_ood_s1:.4f} | fc_only_dpace_sel={fc_ood_s1:.4f} | full_dpace_sel={full_ood_s1:.4f}", flush=True)

    for sname in ("test", "ood"):
        res["bootstrap"][sname] = {}
        for metric in ("stride7_sel", "stride1_sel"):
            res["bootstrap"][sname][metric] = {}
            for a, b in (("d2_fc_only_dpace_sel", "d2_zs"), ("d2_full_dpace_sel", "d2_zs"), ("d2_fc_only_dpace_sel", "d2_full_dpace_sel")):
                pt, lo, hi = seq_bootstrap_ci(res["evals"][a][sname][metric]["per_seq"], res["evals"][b][sname][metric]["per_seq"])
                res["bootstrap"][sname][metric][f"{a}_minus_{b}"] = dict(point=pt, ci95=[lo, hi])
                sig = " *" if (lo > 0 or hi < 0) else ""
                print(f"  BOOT {sname:<4} {metric:<11}: {a} - {b} = {pt:+.4f} [{lo:+.4f}, {hi:+.4f}]{sig}", flush=True)

    # Save fc_only_dpace_sel checkpoint if strictly beats zs on dev AND ood
    if fc_ood_s1 > zs_ood_s1 and best_dev > (res["evals"]["d2_zs"]["dev"]["stride7_sel"]["mean_accepted"], res["evals"]["d2_zs"]["dev"]["stride1_sel"]["mean_accepted"]):
        orig_sd = load_file(str(root / TR.DF2_DIR / "model.safetensors"), device="cpu")
        orig_dtypes = {k: v.dtype for k, v in orig_sd.items()}
        del orig_sd
        out_dir = d2_dir / "r2_dflash2_fc_sel"
        sha, nbytes = TR.save_winner_checkpoint(
            draft_fcsel, out_dir, orig_cfg, orig_dtypes, taps, "pre", "d2_fc_only_dpace_sel",
            meta=dict(best_epoch=best_ep, ood_s1_sel=fc_ood_s1, test_s1_sel=res["evals"]["d2_fc_only_dpace_sel"]["test"]["stride1_sel"]["mean_accepted"]),
        )
        res["fc_sel_saved"] = dict(sha256=sha, bytes=nbytes)
        print(f"SAVED r2_dflash2_fc_sel sha={sha}", flush=True)

    res["elapsed_s"] = time.monotonic() - t0
    out_bytes = (json.dumps(res, indent=2, sort_keys=True) + "\n").encode()
    out_path = d2_dir / "d2_ood_check.json"
    out_path.write_bytes(out_bytes)
    out_sha = hashlib.sha256(out_bytes).hexdigest()
    (d2_dir / "d2_ood_check.json.sha256").write_text(out_sha + "\n")

    # Mirror to Drive
    import shutil
    drv = pathlib.Path("/content/drive/MyDrive/colab-lab/qwen4/runs/inkling2/ib-20261223134719-3fffbd/d2")
    shutil.copy2(out_path, drv / out_path.name)
    shutil.copy2(d2_dir / "d2_ood_check.json.sha256", drv / "d2_ood_check.json.sha256")
    if (d2_dir / "r2_dflash2_fc_sel").exists():
        drv_fc = drv / "r2_dflash2_fc_sel"
        drv_fc.mkdir(parents=True, exist_ok=True)
        for f in (d2_dir / "r2_dflash2_fc_sel").iterdir():
            shutil.copy2(f, drv_fc / f.name)
    print(f"D2_OOD_DONE {out_sha} elapsed_s={res['elapsed_s']:.1f}", flush=True)


if __name__ == "__main__":
    main()

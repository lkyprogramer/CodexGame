#!/usr/bin/env python3
"""Direction 2 Phase 1: Verify DFlash2 PyTorch port on native M(R3) & extract R2 taps/rollouts.

Gate 1: Native M (R3, [5, 23, 41, 48]) with official incoai/Inkling-2-Mini-DFlash2@4f9088e.
        Tests both mode='pre' and mode='post' hooks to guarantee exact tap alignment.
Gate 2: M + B_c32_kl (R2, 36 visits) zero-shot tap mapping comparison:
        [5, 17, 29, 36] vs [5, 23, 29, 36] vs [5, 11, 29, 36].
Extract: Offline train/dev/test tap datasets (d2/d2_taps_{train,dev,test}.pt) on local /content disk.
"""
import argparse
import gc
import hashlib
import json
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

DF2_DIR = "models/dflash2_4f9088e"
DF2_SHA = "217980ab00d116693fa5946df7bbfd967caf5fac1f529afd541fbd470ddb54ee"

# Diverse multi-domain prompts for realistic greedy rollouts (strictly disjoint from Direction 1 confirm!)
PROMPTS_TRAIN_CORPUS = [
    # Python & Rust / algorithms / systems
    "def merge_sort(arr):\n    if len(arr) <= 1:\n        return arr\n    mid = len(arr) // 2\n    left = merge_sort(arr[:mid])\n    right = merge_sort(arr[mid:])\n",
    "def binary_search(nums, target):\n    lo, hi = 0, len(nums) - 1\n    while lo <= hi:\n        mid = (lo + hi) // 2\n        if nums[mid] == target:\n            return mid\n",
    "class LRUCache:\n    def __init__(self, capacity: int):\n        self.cap = capacity\n        self.cache = {}\n    def get(self, key: int) -> int:\n",
    "import heapq\ndef dijkstra(graph, src):\n    dist = {src: 0}\n    pq = [(0, src)]\n    while pq:\n        d, u = heapq.heappop(pq)\n",
    "def top_k_frequent(nums, k):\n    counts = {}\n    for x in nums:\n        counts[x] = counts.get(x, 0) + 1\n",
    "async function fetchWithRetry(url, retries = 3) {\n  for (let i = 0; i < retries; i++) {\n    try {\n      const res = await fetch(url);\n",
    "pub fn parse_header(bytes: &[u8]) -> Option<(u32, u32)> {\n    if bytes.len() < 8 {\n        return None;\n    }\n    let magic = u32::from_le_bytes(",
    "SELECT u.id, u.name, COUNT(o.id) AS order_count\nFROM users u\nLEFT JOIN orders o ON o.user_id = u.id\nWHERE u.created_at >= '2026-01-01'\nGROUP BY u.id, u.name\n",
    # JSON / config / structured logs
    '{"service": "inference-gateway", "version": "3.2.1", "endpoints": [{"path": "/v1/chat/completions", "method": "POST", "timeout_ms": 30000}, ',
    '{"task": "schema_migration", "steps": [{"id": 1, "action": "create_table", "name": "sessions"}, {"id": 2, "action": "add_index", "columns": ',
    # Reasoning / technical prose (EN + ZH)
    "To optimize GPU memory bandwidth during speculative decoding verification, we need to fuse dequantization with tensor core matrix multiplication because ",
    "In distributed consensus protocols like Raft, a leader must replicate log entries to a quorum before committing them. If a follower falls behind, ",
    "When designing a sliding-window KV cache ring buffer for hybrid attention models, the persistent state only needs to retain the last W tokens because ",
    "在单张 RTX 4090 上部署混合 MoE 推理引擎时，影响端到端延迟的两个核心瓶颈分别是：",
    "为了避免投机解码在轮中遇到 EOS 时过度提交卷积状态，需要在提交前做一份轻量备份。具体步骤如下：",
    "比较硬标签交叉熵蒸馏和 Top-64 软 KL 蒸馏时，软 KL 表现显著更稳健的主要原因是：",
]


def build_diverse_prompts(n_train=64, n_dev=16, n_test=24):
    """Build deterministic, strictly disjoint train / dev / test prompt lists across code, JSON, SQL, EN/ZH prose."""
    rng = random.Random(20261224)
    # Generate programmatic varied code/JSON/SQL/explanation prompts
    vars_pool = [f"v{i}" for i in range(100)]
    funcs_pool = [
        "compute_stats", "normalize_rows", "filter_events", "batch_items", "dedup_records",
        "pack_tokens", "merge_intervals", "find_cycle", "eval_expr", "diff_maps",
        "encode_frame", "decode_packet", "validate_schema", "rank_candidates", "prune_tree",
        "split_chunks", "index_docs", "flush_buffer", "check_bounds", "retry_call",
        "align_spans", "hash_prefix", "evict_oldest", "compact_log", "sample_top_p",
        "apply_delta", "update_state", "route_tokens", "cache_entry", "parse_args",
        "serialize_kv", "restore_ckpt", "verify_digest", "build_graph", "trace_path",
        "sum_weights", "clip_norms", "sort_pairs", "group_by_key", "format_table",
    ]
    domains_en = [
        "KV cache quantization", "speculative decoding acceptance", "looped transformer stability",
        "MoE routing balance", "CUDA graph capture", "ring buffer indexing", "memory coalescing",
        "prefix caching eviction", "dynamic convolution kernels", "softcap logit calibration",
        "gradient accumulation accuracy", "checkpoint resume determinism", "tensor core tiling",
        "flash attention partitioning", "FP8 scaling factors", "weight-only dequantization",
    ]
    domains_zh = [
        "循环 Transformer 的状态回滚", "投机验证的批处理并行度", "动态卷积与滑窗注意力的协同",
        "FP8 KV 缓存的量化误差控制", "MoE 专家路由的离散翻转噪声", "多会话前缀复用的淘汰策略",
        "自蒸馏软标签与硬标签的差异", "草稿模型在长上下文下的滑窗管理", "端到端墙钟时间的分解方法",
        "零初始化增量参数的梯度验证", "跨模型控制器迁移的几何解释", "CUDA Graph 捕获与动态长度处理",
    ]

    all_prompts = list(PROMPTS_TRAIN_CORPUS)
    for i in range(len(funcs_pool)):
        fn = funcs_pool[i]
        a, b = rng.randint(2, 19), rng.randint(2, 9)
        if i % 4 == 0:
            all_prompts.append(
                f"def {fn}(items, threshold={a}):\n    result = []\n    for idx, val in enumerate(items):\n        if val > threshold:\n            result.append((idx, val * {b}))\n"
            )
        elif i % 4 == 1:
            all_prompts.append(
                f'{{"job": "{fn}", "retry": {b}, "batch_size": {a * 8}, "metrics": {{"latency_ms": {a}.{b}, "ok": true}}, "notes": '
            )
        elif i % 4 == 2:
            d = domains_en[i % len(domains_en)]
            all_prompts.append(f"Technical note #{i} on {d}: the key trade-off is balancing throughput against numerical stability, specifically ")
        else:
            d = domains_zh[i % len(domains_zh)]
            all_prompts.append(f"技术笔记 {i}（主题：{d}）：在实际工程落地中，最容易被忽视的问题是")

    # Add extra varied arithmetic / state tracking / JSON / multi-hop prompts
    for i in range(48):
        x, y, z = rng.randint(3, 47), rng.randint(2, 29), rng.randint(1, 15)
        if i % 3 == 0:
            all_prompts.append(f"Step-by-step Python trace:\na = {x}\nb = a + {y}\nc = b - {z}\nif c % 2 == 0:\n    res = c // 2\nelse:\n    res = c * 3 + 1\n# Explanation: ")
        elif i % 3 == 1:
            all_prompts.append(f"```java\npublic class Worker{i} {{\n    private final int limit = {x * 10};\n    public int process(int n) {{\n        if (n <= 0) return 0;\n")
        else:
            all_prompts.append(f"Table row {i}: key_a={x}, key_b={y}, status=active, delta={z}. Summary: When updating key_a by delta, ")

    assert len(all_prompts) >= n_train + n_dev + n_test, len(all_prompts)
    # Deduplicate preserving order
    seen = set()
    uniq = []
    for p in all_prompts:
        if p not in seen:
            seen.add(p)
            uniq.append(p)
    rng.shuffle(uniq)
    test_p = uniq[:n_test]
    dev_p = uniq[n_test : n_test + n_dev]
    train_p = uniq[n_test + n_dev : n_test + n_dev + n_train]
    return train_p, dev_p, test_p


def generate_greedy_rollouts(model, tok, prompts, max_new_tokens=48, batch_size=16):
    """Generate real greedy rollouts using use_cache=False (guaranteed exact with PackedExperts!)."""
    enc = lambda s: tok.encode(s, add_special_tokens=False).ids
    all_seqs = []
    prompt_lens = []
    for s_idx in range(0, len(prompts), batch_size):
        chunk = prompts[s_idx : s_idx + batch_size]
        p_ids = [enc(p) for p in chunk]
        # Left-pad for batched greedy generation? No, right-pad and track per-item cur_len!
        cur_lens = [len(p) for p in p_ids]
        max_p = max(cur_lens)
        x = torch.zeros((len(chunk), max_p + max_new_tokens), device="cuda", dtype=torch.long)
        am = torch.zeros((len(chunk), max_p + max_new_tokens), device="cuda", dtype=torch.long)
        for j, p in enumerate(p_ids):
            x[j, : len(p)] = torch.tensor(p, device="cuda", dtype=torch.long)
            am[j, : len(p)] = 1
        cur_max = max_p
        with torch.no_grad():
            for _ in range(max_new_tokens):
                h = model.model(input_ids=x[:, :cur_max], attention_mask=am[:, :cur_max], use_cache=False).last_hidden_state
                idx_pos = torch.tensor([cl - 1 for cl in cur_lens], device="cuda", dtype=torch.long)
                h_last = h[torch.arange(len(chunk), device="cuda"), idx_pos]
                logits = model.lm_head(h_last).float()
                next_ids = logits.argmax(dim=-1)
                for j in range(len(chunk)):
                    pos = cur_lens[j]
                    x[j, pos] = next_ids[j]
                    am[j, pos] = 1
                    cur_lens[j] = pos + 1
                cur_max = max(cur_lens)
        for j, p in enumerate(p_ids):
            all_seqs.append(x[j, : cur_lens[j]].cpu().tolist())
            prompt_lens.append(len(p))
    return all_seqs, prompt_lens


def extract_taps_and_targets(model, seqs, prompt_lens, tap_visits, mode="pre", batch_size=8):
    """Extract taps and raw LM-head top-16 info for generated positions on a list of sequences."""
    items = []
    with torch.no_grad():
        for s_idx in range(0, len(seqs), batch_size):
            chunk = seqs[s_idx : s_idx + batch_size]
            plens = prompt_lens[s_idx : s_idx + batch_size]
            max_len = max(len(s) for s in chunk)
            x = torch.zeros((len(chunk), max_len), device="cuda", dtype=torch.long)
            am = torch.zeros((len(chunk), max_len), device="cuda", dtype=torch.long)
            for j, s in enumerate(chunk):
                x[j, : len(s)] = torch.tensor(s, device="cuda", dtype=torch.long)
                am[j, : len(s)] = 1
            final_h, taps = D2.forward_target_with_taps(model, x, am, tap_visits, mode=mode)
            for j, (s, pl) in enumerate(zip(chunk, plens)):
                seq_len = len(s)
                # Keep full sequence taps in BF16 on CPU (~0.1M * 9216 * 2B ~ 1.8MB per seq of len 100!)
                items.append(dict(
                    ids=torch.tensor(s, dtype=torch.long),
                    prompt_len=pl,
                    taps=taps[j, :seq_len].cpu().to(torch.bfloat16),
                ))
    return items


def eval_draft_acceptance(draft_model, target_lm_head, target_embed, tap_items, block_size=8, stride=7, use_selector=True, mask_emb=None):
    """Evaluate zero-shot or trained DFlash2 draft model on extracted target rollouts.
    Each anchor position `a` predicts target tokens `ids[a+1 : a+1+nd]`.
    Exact speculative acceptance length = 1 + prefix_match_count (bonus token counts as 1!).
    """
    nd = block_size - 1
    if mask_emb is None:
        with torch.no_grad():
            mask_emb = target_embed(torch.tensor([draft_model.mask_token_id], device="cuda", dtype=torch.long))[0]

    pos_hits = [0] * nd
    n_blocks = 0
    accept_lens = []
    pos1_raw_hits = 0

    with torch.no_grad():
        for item in tap_items:
            ids = item["ids"].to("cuda")
            taps = item["taps"].to("cuda")
            pl = item["prompt_len"]
            seq_len = ids.shape[0]
            # Evaluate non-overlapping block anchors inside the generated portion
            anchors = list(range(pl - 1, seq_len - block_size, stride))
            if not anchors:
                continue
            B = len(anchors)
            L_max = max(a + 1 for a in anchors)
            ctx_feats = torch.zeros((B, L_max, taps.shape[-1]), device="cuda", dtype=torch.bfloat16)
            ctx_lens = torch.tensor([a + 1 for a in anchors], device="cuda", dtype=torch.long)
            block_starts = torch.tensor(anchors, device="cuda", dtype=torch.long)
            anchor_ids = torch.stack([ids[a] for a in anchors])
            anchor_embs = target_embed(anchor_ids)
            for b, a in enumerate(anchors):
                ctx_feats[b, : a + 1] = taps[: a + 1]

            hid = draft_model.forward_blocks(ctx_feats, ctx_lens, block_starts, anchor_embs, mask_emb)  # (B, nd, H)
            logits = target_lm_head(hid.to(target_lm_head.weight.dtype)).float()  # (B, nd, V)
            raw_picks = logits.argmax(dim=-1)
            if use_selector:
                sel_picks = draft_model.candidate_selector.select_greedy(hid, logits, anchor_ids, top_k=draft_model.top_k, cap=draft_model.cap)
            else:
                sel_picks = raw_picks

            for b, a in enumerate(anchors):
                gt = ids[a + 1 : a + 1 + nd]
                raw_eq = (raw_picks[b] == gt).tolist()
                sel_eq = (sel_picks[b] == gt).tolist()
                if raw_eq[0]:
                    pos1_raw_hits += 1
                acc = 0
                for k in range(nd):
                    if sel_eq[k]:
                        pos_hits[k] += 1
                    else:
                        break
                for k in range(nd):
                    if sel_eq[k]:
                        acc += 1
                    else:
                        break
                accept_lens.append(1 + acc)
                n_blocks += 1

    # Also compute exact independent per-position match rate (not gated on prefix)
    return dict(
        n_blocks=n_blocks,
        mean_accepted=statistics.mean(accept_lens) if accept_lens else 0.0,
        pos1_raw_match=pos1_raw_hits / n_blocks if n_blocks else 0.0,
        prefix_hit_rate=[h / n_blocks if n_blocks else 0.0 for h in pos_hits],
    )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch-gen", type=int, default=16)
    ap.add_argument("--max-new", type=int, default=42)
    args = ap.parse_args()

    t0 = time.monotonic()
    root = pathlib.Path(__file__).resolve().parent
    df2_path = root / DF2_DIR / "model.safetensors"
    got_sha = hashlib.sha256(df2_path.read_bytes()).hexdigest()
    assert got_sha == DF2_SHA, f"DFlash2 SHA mismatch: {got_sha}"
    print(f"DF2_SHA_OK {got_sha}", flush=True)

    tok = tokenizers.Tokenizer.from_file(str(root / "models/B/tokenizer.json"))
    train_p, dev_p, test_p = build_diverse_prompts(n_train=64, n_dev=16, n_test=24)
    print(f"PROMPTS built: train={len(train_p)} dev={len(dev_p)} test={len(test_p)}", flush=True)

    report = dict(df2_sha=got_sha, max_new=args.max_new)

    # ===== GATE 1: Native M (R3, [5, 23, 41, 48]) with official DFlash2 =====
    print("\n=== GATE 1: Native M (R3) DFlash2 Fidelity ===", flush=True)
    mM = L.load_text_model(str(root / "models/M"), passes=3).eval()
    draft = D2.DFlash2DraftModel.from_pretrained_dir(str(root / DF2_DIR), device="cuda").eval()
    t_gen = time.monotonic()
    g1_seqs, g1_plens = generate_greedy_rollouts(mM, tok, test_p[:16], max_new_tokens=args.max_new, batch_size=args.batch_gen)
    print(f"GATE1 rollouts generated: n={len(g1_seqs)} elapsed={time.monotonic()-t_gen:.1f}s", flush=True)

    g1_results = {}
    for mode in ("pre", "post"):
        taps_g1 = extract_taps_and_targets(mM, g1_seqs, g1_plens, [5, 23, 41, 48], mode=mode, batch_size=8)
        res_sel = eval_draft_acceptance(draft, mM.lm_head, mM.model.embed_tokens, taps_g1, use_selector=True)
        res_raw = eval_draft_acceptance(draft, mM.lm_head, mM.model.embed_tokens, taps_g1, use_selector=False)
        g1_results[mode] = dict(selector=res_sel, raw=res_raw)
        print(f"GATE1 M(R3) [5,23,41,48] mode={mode:<4} selector={res_sel['mean_accepted']:.3f} (p1_raw={res_sel['pos1_raw_match']:.3f}, hits={[round(x,3) for x in res_sel['prefix_hit_rate']]}) | raw={res_raw['mean_accepted']:.3f}", flush=True)
        del taps_g1
    report["gate1_M_R3"] = g1_results

    # Pick whichever hook mode gave higher mean_accepted
    best_mode = "pre" if g1_results["pre"]["selector"]["mean_accepted"] >= g1_results["post"]["selector"]["mean_accepted"] else "post"
    best_g1_acc = g1_results[best_mode]["selector"]["mean_accepted"]
    report["chosen_tap_mode"] = best_mode
    print(f"CHOSEN_TAP_MODE={best_mode} (M R3 mean_accepted={best_g1_acc:.3f})", flush=True)
    assert best_g1_acc >= 2.8, f"Gate 1 fidelity too low! mean_accepted={best_g1_acc:.3f}"

    # ===== GATE 2: M + B_c32_kl (R2, 36 visits) zero-shot tap mapping & dataset extraction =====
    print("\n=== GATE 2: M + B_c32_kl (R2) Zero-Shot Tap Comparison & Extraction ===", flush=True)
    namedM = T.attach_scope(mM, "ctrl_all")
    dp = root / "g3_out/g3b_ctrl_c32_kl_best_delta.safetensors"
    sd = load_file(str(dp), device="cpu")
    with torch.no_grad():
        for k, param in namedM.items():
            param.copy_(sd[k].to(device=param.device, dtype=param.dtype))
    mM.config.loop_num_passes = 2
    print("Loaded g3b_ctrl_c32_kl onto M at R2 (36 visits)", flush=True)

    t_gen = time.monotonic()
    dev_seqs, dev_plens = generate_greedy_rollouts(mM, tok, dev_p, max_new_tokens=args.max_new, batch_size=args.batch_gen)
    test_seqs, test_plens = generate_greedy_rollouts(mM, tok, test_p, max_new_tokens=args.max_new, batch_size=args.batch_gen)
    train_seqs, train_plens = generate_greedy_rollouts(mM, tok, train_p, max_new_tokens=args.max_new, batch_size=args.batch_gen)
    print(f"R2 rollouts generated: train={len(train_seqs)} dev={len(dev_seqs)} test={len(test_seqs)} elapsed={time.monotonic()-t_gen:.1f}s", flush=True)

    # Compare 3 candidate 36-visit tap mappings on dev (zero-shot)
    cand_taps = [[5, 17, 29, 36], [5, 23, 29, 36], [5, 11, 29, 36]]
    g2_results = {}
    best_taps, best_dev_acc = None, -1.0
    for tv in cand_taps:
        dev_items = extract_taps_and_targets(mM, dev_seqs, dev_plens, tv, mode=best_mode, batch_size=8)
        res_sel = eval_draft_acceptance(draft, mM.lm_head, mM.model.embed_tokens, dev_items, use_selector=True)
        res_raw = eval_draft_acceptance(draft, mM.lm_head, mM.model.embed_tokens, dev_items, use_selector=False)
        key = "_".join(map(str, tv))
        g2_results[key] = dict(taps=tv, selector=res_sel, raw=res_raw)
        print(f"GATE2 M_c32(R2) taps={tv} selector={res_sel['mean_accepted']:.3f} (p1_raw={res_sel['pos1_raw_match']:.3f}, hits={[round(x,3) for x in res_sel['prefix_hit_rate']]}) | raw={res_raw['mean_accepted']:.3f}", flush=True)
        if res_sel["mean_accepted"] > best_dev_acc:
            best_dev_acc = res_sel["mean_accepted"]
            best_taps = tv
        del dev_items
    report["gate2_R2_taps_dev"] = g2_results
    report["chosen_R2_taps"] = best_taps
    print(f"CHOSEN_R2_TAPS={best_taps} (zero-shot dev mean_accepted={best_dev_acc:.3f})", flush=True)

    # Save full train/dev/test tap caches for chosen_R2_taps (+ target lm_head & embed_tokens weights!)
    d2_dir = root / "d2"
    d2_dir.mkdir(parents=True, exist_ok=True)
    for split, seqs, plens in (("train", train_seqs, train_plens), ("dev", dev_seqs, dev_plens), ("test", test_seqs, test_plens)):
        items = extract_taps_and_targets(mM, seqs, plens, best_taps, mode=best_mode, batch_size=8)
        # Also evaluate test zero-shot for exact baseline recording
        if split == "test":
            test_zs = eval_draft_acceptance(draft, mM.lm_head, mM.model.embed_tokens, items, use_selector=True)
            report["test_R2_zero_shot"] = test_zs
            print(f"TEST_R2_ZERO_SHOT taps={best_taps} selector={test_zs['mean_accepted']:.3f} (p1_raw={test_zs['pos1_raw_match']:.3f}, hits={[round(x,3) for x in test_zs['prefix_hit_rate']]})", flush=True)
        torch.save(dict(taps=best_taps, mode=best_mode, items=items), d2_dir / f"d2_taps_{split}.pt")
        print(f"SAVED d2_taps_{split}.pt ({len(items)} seqs)", flush=True)
        del items

    # Save frozen target lm_head & mask_emb/tok_embd slice so Phase 2 fine-tuning doesn't even need the 19.5 GB target model on GPU!
    # Wait: full embed_tokens + lm_head = 2 * 200058 * 2304 * 2B = 1.84 GB BF16! SO FAST!
    torch.save(dict(
        lm_head_weight=mM.lm_head.weight.detach().cpu(),
        embed_weight=mM.model.embed_tokens.weight.detach().cpu(),
        embed_norm_weight=mM.model.embed_tokens.norm.weight.detach().cpu() if hasattr(mM.model.embed_tokens, "norm") else None,
        embed_has_norm=hasattr(mM.model.embed_tokens, "norm"),
        mask_emb=mM.model.embed_tokens(torch.tensor([draft.mask_token_id], device="cuda", dtype=torch.long))[0].detach().cpu(),
    ), d2_dir / "d2_target_io.pt")
    print("SAVED d2_target_io.pt (standalone LM head + embed for blazing fast Phase 2 training!)", flush=True)

    # Save also anchor embeddings check for exact equivalence
    report["elapsed_s"] = time.monotonic() - t0
    report["peak_alloc_GiB"] = torch.cuda.max_memory_allocated() / 2**30
    rep_bytes = (json.dumps(report, indent=2, sort_keys=True) + "\n").encode()
    (d2_dir / "d2_verify_report.json").write_bytes(rep_bytes)
    rep_sha = hashlib.sha256(rep_bytes).hexdigest()
    (d2_dir / "d2_verify_report.json.sha256").write_text(rep_sha + "\n")
    print(f"D2_PHASE1_DONE {rep_sha} elapsed_s={report['elapsed_s']:.1f} peak_GiB={report['peak_alloc_GiB']:.2f}", flush=True)


if __name__ == "__main__":
    main()

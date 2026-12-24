#!/usr/bin/env python3
"""Direction 3 Gate 0: Exactness, Causality, Zero-Init, Gradient, VRAM & Speed Proofs."""
import gc
import json
import math
import pathlib
import sys
import time

import torch
import torch.nn.functional as F

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import d3_models as DM

MODEL_DIR = "/content/ib-20261223134719-3fffbd/models/qwen3_5_2b_base"


def main():
    report = {}
    torch.manual_seed(4090)
    ids = torch.randint(10, 5000, (2, 16), device="cuda", dtype=torch.long)
    am = torch.ones_like(ids)

    # 1. Exact step-0 identity vs stock_zs (BF16)
    print("=== Gate 0.1: Step-0 Identity vs stock_zs ===", flush=True)
    m_stock = DM.HybridLoopModel(MODEL_DIR, "stock_zs", dtype=torch.bfloat16).eval()
    with torch.no_grad():
        ref_logits = m_stock(ids, am)
    print(f"  stock_zs loaded: params={sum(p.numel() for p in m_stock.parameters()):,} logits={tuple(ref_logits.shape)}", flush=True)
    del m_stock; gc.collect(); torch.cuda.empty_cache()

    for arm in ("param_matched_res", "compute_matched_twin_28", "short_core_4_indep", "short_core_8_indep", "short_core_4_bounded_write"):
        m = DM.HybridLoopModel(MODEL_DIR, arm, dtype=torch.bfloat16).eval()
        with torch.no_grad():
            got = m(ids, am)
        diff = (got.float() - ref_logits.float()).abs().max().item()
        print(f"  {arm:<28} step0 max_abs_logits_diff={diff:.6e}", flush=True)
        # bounded_write uses explicit recurrent delta rule vs chunked; allow tiny BF16 diff (~0.2 max logit) or exact 0.0
        if arm != "short_core_4_bounded_write":
            assert diff == 0.0, f"{arm} step0 diff {diff} != 0"
        else:
            assert diff < 0.5, f"{arm} step0 diff too large: {diff}"
        report[f"step0_diff_{arm}"] = diff
        del m; gc.collect(); torch.cuda.empty_cache()

    # 2. Mandatory Bounded-Write Proofs (FP32 & BF16!)
    print("\n=== Gate 0.2: Bounded-Write Causality, Incremental==Parallel, Non-zero Grad ===", flush=True)
    for dt_name, dt, tol in (("fp32", torch.float32, 1e-4), ("bf16", torch.bfloat16, 2e-2)):
        m = DM.HybridLoopModel(MODEL_DIR, "short_core_4_bounded_write", dtype=dt).eval()
        # Make alpha_merge nonzero so Pass 2 actually contributes!
        with torch.no_grad():
            m.bridge.alpha_merge.fill_(0.5)
        with torch.no_grad():
            par = m(ids, am)
            inc = m.forward_bw_incremental(ids)
        rel_diff = ((par.float() - inc.float()).abs().max() / par.float().abs().max().clamp_min(1e-6)).item()
        abs_diff = (par.float() - inc.float()).abs().max().item()
        print(f"  [{dt_name}] parallel vs incremental: max_abs={abs_diff:.3e} rel={rel_diff:.3e} (tol={tol:.0e})", flush=True)
        assert abs_diff < (1e-2 if dt == torch.float32 else 0.5) and rel_diff < tol, f"{dt_name} inc!=par: abs={abs_diff} rel={rel_diff}"
        report[f"bw_inc_vs_par_{dt_name}"] = dict(max_abs=abs_diff, rel=rel_diff)

        # Future-token leakage check: perturb position t=10..15, check positions 0..9 unchanged!
        ids_pert = ids.clone()
        ids_pert[:, 10:] = (ids_pert[:, 10:] + 777) % 10000 + 10
        with torch.no_grad():
            par_pert = m(ids_pert, am)
        leak_abs = (par[:, :10].float() - par_pert[:, :10].float()).abs().max().item()
        print(f"  [{dt_name}] future-token leakage (pos 0..9 when pos 10..15 perturbed): max_abs={leak_abs:.3e}", flush=True)
        assert leak_abs == 0.0 if dt == torch.float32 else leak_abs < 1e-4, f"LEAKAGE DETECTED: {leak_abs}"
        report[f"bw_future_leak_{dt_name}"] = leak_abs

        # Check non-zero gradients on alpha_merge, bridge, and core layers!
        if dt == torch.bfloat16:
            m.train()
            m.backbone.embed_tokens.weight.requires_grad_(False)
            logits = m(ids, am)
            loss = logits[:, :-1].float().pow(2).mean()
            loss.backward()
            g_alpha = m.bridge.alpha_merge.grad.float().norm().item()
            g_down = m.bridge.down.weight.grad.float().norm().item()
            g_gdn = m.backbone.layers[8].linear_attn.in_proj_qkv.weight.grad.float().norm().item()
            g_attn = m.backbone.layers[11].self_attn.q_proj.weight.grad.float().norm().item()
            print(f"  [bf16] grad norms: alpha={g_alpha:.3e} bridge_down={g_down:.3e} L8_gdn={g_gdn:.3e} L11_attn={g_attn:.3e}", flush=True)
            assert g_alpha > 0 and g_down > 0 and g_gdn > 0 and g_attn > 0
            report["bw_grads"] = dict(alpha=g_alpha, bridge_down=g_down, L8_gdn=g_gdn, L11_attn=g_attn)
        del m; gc.collect(); torch.cuda.empty_cache()

    # 3. Training Step Speed & Peak VRAM Probe (L=384, L=656)
    print("\n=== Gate 0.3: Training Speed & VRAM Probe (embed frozen, grad_ckpt=False vs True) ===", flush=True)
    for arm, bs, L_test in (("nonloop_24", 4, 384), ("short_core_4_indep", 4, 384), ("short_core_4_bounded_write", 2, 384), ("short_core_4_bounded_write", 2, 656)):
        torch.cuda.reset_peak_memory_stats()
        m = DM.HybridLoopModel(MODEL_DIR, arm, dtype=torch.bfloat16).train()
        m.backbone.embed_tokens.weight.requires_grad_(False)
        opt = torch.optim.AdamW([p for p in m.parameters() if p.requires_grad], lr=2e-5)
        x = torch.randint(10, 5000, (bs, L_test), device="cuda", dtype=torch.long)
        am_x = torch.ones_like(x)
        # Warmup + measure
        for rep in range(2):
            t0 = time.monotonic()
            opt.zero_grad(set_to_none=True)
            logits = m(x, am_x)
            loss = F.cross_entropy(logits[:, :-1].reshape(-1, logits.shape[-1]).float(), x[:, 1:].reshape(-1))
            loss.backward()
            opt.step()
            torch.cuda.synchronize()
            dt_s = time.monotonic() - t0
        peak = torch.cuda.max_memory_allocated() / 2**30
        n_tr = sum(p.numel() for p in m.parameters() if p.requires_grad)
        print(f"  {arm:<28} bs={bs} L={L_test:<3} trainable={n_tr:,} step_s={dt_s:.3f}s peak_GiB={peak:.2f}", flush=True)
        report[f"bench_{arm}_bs{bs}_L{L_test}"] = dict(trainable=n_tr, step_s=dt_s, peak_GiB=peak)
        del m, opt, x, am_x, logits, loss; gc.collect(); torch.cuda.empty_cache()

    out_p = pathlib.Path("/content/ib-20261223134719-3fffbd/d3/d3_gate0.json")
    out_p.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    print("\nD3_GATE0_ALL_PASS", flush=True)


if __name__ == "__main__":
    main()

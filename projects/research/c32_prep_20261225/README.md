# C32 Zero-4090 Advance Preparation Suite (`2026-12-25`)

CPU-only advance preparation packages for the **C32 Cross-Depth Controller Alignment & DraftPort** research program (see [C32-Paper-Direction-Independent-Audit-and-Strategy-20261225.md](../C32-Paper-Direction-Independent-Audit-and-Strategy-20261225.md)). All components were implemented and unit-tested locally on CPU without touching the active RTX 4090 (`Qwen4` gate / production) or main `inkling-4090-engine` checkout.

---

## Package Overview

| Package | Location | Purpose | Verification |
| --- | --- | --- | --- |
| **1. Engine FP32 C32 Delta Loader** | `inkling-4090-engine` branch `origin/exp/c32-delta` (rebased on `535540a`) | Load-time FP32 additive controller delta (`ASTRAL_C32_DELTA=/path/to/delta.safetensors`) for all 145 Inkling core controller tensors (`msg_query`, `down`, `gain_forget`); `+0 B` runtime VRAM, `0` extra kernel launches | `cargo fmt --check`, `5/5` `inkling::c32::tests::*` (incl. real 108 MB exported `.safetensors`), `149/149` crate tests |
| **2. Spectral Audit & Zero-Retraining Control Deltas** | [svd_tools/README.md](svd_tools/README.md) (12 `.safetensors` deterministically regenerable via `build_spectral_and_control_deltas.py`) | Exact `float64` SVD audit across 5 donors (`s4090/s4091/s4092`, `c32_hard`, `c22_hard`) + 12 zero-retraining `.safetensors` variants (`svd_r{1,2,4,8,16}`, `gates_only`, `query_only`, `up_gates_only`, `ensemble_3seed`, `perm_layers`, `perm_ports`, `rand_ortho_matched_svd`) | `7/7` tests in [test_spectral_and_control_deltas.py](svd_tools/test_spectral_and_control_deltas.py) (incl. all 12 SHA-256 & 145-key schemas) |
| **3. Multi-Token Counterfactual Probe (`mt_probe_v1`)** | [eval_suite/README.md](eval_suite/README.md) | 48 `dev` + 96 `pilot` paired `(orig, cf)` multi-token prompts across `json_transform`, `graph_path`, and `code_patch`, plus AST-sandboxed offline scorer, early-vs-late exposure-bias diagnostics, exact McNemar test, and world-clustered stratified bootstrap | `17/17` tests in [test_mt_probe.py](eval_suite/test_mt_probe.py); `144/144` reference `PASS`, `0/144` cross-swap `PASS` |
| **4. DraftPort Solver, Equal-Clock KL & D5 Softcap Patch** | [draftport_and_patches/README.md](draftport_and_patches/README.md) | Streaming FP64 Cholesky ridge solver (`b0`, `b0_anchored`, `b1_affine`) + byte-preserving 81-key `DFlash2` BF16 `fc.weight` exporter, equal-clock `c22_kl` / `c32_kl_tail` / `r2_temp_matched_kl` distillation module, and dual `softcap=30.0` / raw `D5` KL evaluator | `14/14` tests in [test_draftport_and_patches.py](draftport_and_patches/test_draftport_and_patches.py) (incl. real `g3_teachers_B.json.gz` schema & entropy match) |

---

## Key Pre-GPU Scientific Findings (`svd_tools/spectral_audit.json`)

1. **Low-Dimensional Controller Tangent Subspace (`[事实]`)**:
   - Across all 144 `MessageGate` matrices, `s4090` (`c32_kl`) has mean **stable rank `2.76 / 64`** (`ensemble_3seed`: **`2.55 / 64`**, capturing **`66.1%`** Frobenius energy at rank `4` and **`76.7%`** at rank `8`).
   - `delta_query` (`[12, 4, 2304]`) accounts for only **`0.685%`** of total delta energy (`||delta_query||_F = 0.289` vs `||gates||_F = 3.479`), motivating the zero-cost `gates_only` vs `query_only` causal isolation.
2. **Cross-Seed Subspace Invariance & Geometric Separation of R3 vs R2 Supervision (`[事实]`)**:
   - Across independent seeds (`s4090` vs `s4091` / `s4092`), top-4 left singular subspaces on `forget_gate_proj` and `message_gate_proj` (`R^2304`, random baseline `4/2304 = 0.00174`) achieve **`0.306–0.363` overlap (`176x–209x` random)**.
   - Crucially, `s4090` (`c32_kl`, R3 teacher) aligns tightly with `c32_hard` (R3 argmax teacher: global `cos = 0.583`, gate top-4 `U` overlap `0.450`), while diverging sharply from same-depth `c22_hard` (R2 argmax teacher: global `cos = 0.314`, gate top-4 `U` overlap `0.149–0.155`). This provides direct parameter-space evidence that R3 cross-depth supervision steers a distinct controller direction rather than merely sharpening native R2 logits.

---

## Ready-to-Run Playbook When GPU Window Opens

### A. RTX 4090 (`inkling-4090-engine` Native Evaluation — Zero Training Needed)

1. Checkout `origin/exp/c32-delta` on the 4090 host (`git fetch origin exp/c32-delta && git checkout exp/c32-delta`), regenerate the 12 `.safetensors` variants in ~35 s via `python3 svd_tools/build_spectral_and_control_deltas.py --donor-dir <g3_donors> --out-weights-dir <weights_out>` (verified against [weights_manifest.json](svd_tools/weights_manifest.json)), and sync selected variants to 4090.
2. Build and run native R2 (`ASTRAL_PASSES=2`) vs R2+C32 (`ASTRAL_PASSES=2 ASTRAL_C32_DELTA=...`) vs native R3 (`ASTRAL_PASSES=3`) on `A1` (`UD-Q4_K_XL`) and `D5` (`NVFP4`):
   - Exact zero-delta bitwise gate (`c32` unset vs all-zero delta).
   - SVD rank curve (`r=1, 2, 4, 8, 16, full`, `ensemble_3seed`), component ablations (`gates_only`, `query_only`, `up_gates_only`), and spectrum-matched negative controls (`perm_layers`, `perm_ports`, `rand_ortho_matched_svd`) on `formal_confirm.jsonl` and `eval_suite/mt_pilot.jsonl`.
   - Score multi-token predictions offline:
     ```bash
     python3 eval_suite/score_mt_probe.py \
       --dataset eval_suite/mt_pilot.jsonl \
       --predictions r2_c32_preds.jsonl \
       --baseline r2_native_preds.jsonl \
       --out mt_pilot_r2_c32_vs_native.json
     ```
3. **DraftPort (`DFlash2` R2 Feature Tap Alignment)**:
   - Dump paired `[5, 17, 29, 36]` R2 taps `X` and `[5, 21, 35, 48]` R3 taps `Z` into `StreamingRidgeStats` shards, run `draftport_ridge.py eval-grid` + `export-safetensors` to produce a patched `DFlash2` checkpoint (`fc.weight` `[2304, 9216]` BF16), and measure speculative decoding acceptance `alpha` (`tau`) and `tok/s` under `ASTRAL_PASSES=2`.

### B. Colab A100 / L4 (Equal-Clock `c22_kl` Control & `D5` Softcap Check)

1. Plug [c32_loss_and_clock_objectives.py](draftport_and_patches/c32_loss_and_clock_objectives.py) into `g3_ctrl_distill.py` (`kit.zip`) to run equal-clock (`max_steps=400`, identical LR decay & fixed-step checkpointing) **`c22_kl`**, **`r2_temp_matched_kl`**, and **`c32_kl_tail`** (`3 seeds`), directly testing `H1` without confounding LR schedule or soft-vs-hard loss type.
2. Plug [d5_softcap_kl.py](draftport_and_patches/d5_softcap_kl.py) into `d5_loopquant.py` to reconcile post-`softcap(30)` vs pre-softcap `D5` KL on one calibration batch (~10 min).

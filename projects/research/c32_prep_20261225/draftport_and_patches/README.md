# DraftPort, Equal-Clock KL Objectives, and D5 Softcap Patch

Standalone Python modules prepared for 36-visit R2 (`[5, 17, 29, 36]`) DFlash2 alignment, equal-clock C22/C32 distillation, and D5 `logit_softcap(30)` reconciliation. All modules depend only on the Python standard library, `numpy`, and `torch` (no external `safetensors` package required).

## Files

- `draftport_ridge.py`
  - `StreamingRidgeStats`: FP64 sufficient statistics (`n`, `sum_x`, `sum_z`, `sum_xx`, `sum_zx`, `sum_zz_norm2`) with `.save_npz` / `.load_npz`, associative `.merge`, exact `train_metrics` without re-reading shards, and fail-closed paired `r2_token_ids == r3_token_ids` + finite-value checks.
  - Three FP64 Cholesky solvers (`torch.linalg.cholesky_ex` + `torch.cholesky_solve`), recording both `lam` and `lam_eff = N * lam`:
    - `solve_b0_ridge(stats, lam)`: uncentered bias-free ridge.
    - `solve_b0_anchored(stats, W0, lam)`: bias-free ridge anchored to original `fc.weight` (`W0`).
    - `solve_b1_affine(stats, lam)`: centered affine ridge `(W, b)` via covariance.
  - `evaluate_projection` / `evaluate_lambda_grid`: reports `pre_norm_mse`, `pre_norm_r2`, `pre_norm_cos`, and `post_rmsnorm_cos`.
  - `export_patched_dflash2_safetensors`: verifies `fc.weight` shape/dtype (`BF16`), rounds FP32 to BF16 (round-to-nearest-even), copies all other tensors verbatim byte-for-byte, verifies SHA-256 of every untouched tensor, and writes a JSON receipt.
  - CLI subcommands: `eval-grid` and `export-safetensors`.

- `c32_loss_and_clock_objectives.py`
  - Five objectives matching the `g3_teachers_B.json.gz` schema:
    - `c32_kl`: historical R3 top-64 renormalized KL.
    - `c22_kl`: same-depth R2 top-64 renormalized KL (H1 control).
    - `c32_kl_tail` / `c22_kl_tail`: proper 65-bucket full-mass KL using complement `logsumexp` and FP64 mass balance.
    - `r2_temp_matched_kl`: R2 top-64 KL scaled by train-fitted inverse temperature `beta*` matching R3 mean conditional top-64 entropy (`fit_r2_temperature_to_r3_entropy`).
  - `equalized_cosine_lr` / `set_optimizer_lr` and `CheckpointTracker` (tracks fixed-step checkpoint separately from dev-selected best).

- `d5_softcap_kl.py`
  - Drop-in replacement (`compute_eval_metrics_dual`) for `d5_loopquant.py:compute_eval_metrics` computing full-vocab `KL(p_ref || p_quant)`, `flip_rate`, and `nll_delta` under both `softcap=30.0` and `softcap=None` in one pass, plus `format_reconciliation_table`.

- `test_draftport_and_patches.py`
  - CPU `unittest` suite covering streaming merge equivalence, anchored limits and rank-deficiency handling, fail-closed guards, 81-key BF16 safetensors byte-identity export, tail KL non-negativity/mass sensitivity/near-unit-mass stability, entropy temperature matching, LR clock & checkpoint tracking, and D5 softcap outlier bounding.

## Run Tests

```bash
/opt/homebrew/bin/python3.11 -m unittest -v test_draftport_and_patches.py
```

To also run the optional real-teacher schema test, pass the file path via environment variable:

```bash
G3_TEACHERS_PATH=/path/to/g3_teachers_B.json.gz /opt/homebrew/bin/python3.11 -m unittest -v test_draftport_and_patches.py
```

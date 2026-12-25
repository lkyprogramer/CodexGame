# C32 CPU Spectral Audit & Control Delta Generator (`svd_tools`)

Reproducible CPU toolset for exact `float64` SVD spectral auditing of Inkling C32 controller delta checkpoints (145 `F32` tensors: 144 `MessageGate` matrices + `model.message_input.delta_query`) and generation of zero-retraining probe, ablation, ensemble, and norm-/spectrum-preserving negative-control `.safetensors` files.

- Zero dependency on external `safetensors` pip packages (pure Python `struct` + `json` + `numpy`).
- Paths are passed exclusively via CLI arguments; manifests and reports record only basenames, SHA-256 hashes, shapes, and numerical metrics.

## Files

- `build_spectral_and_control_deltas.py`: schema/hash verifier, exact `float64` SVD & pairwise subspace overlap analyzer, and 12-variant `.safetensors` exporter.
- `test_spectral_and_control_deltas.py`: synthetic unit tests plus end-to-end verification of exported `.safetensors` artifacts when `C32_WEIGHTS_DIR` is set.
- `spectral_audit.json`: exact spectral summaries (`s4090`, `s4091`, `s4092`, optional `c32_hard`, `c22_hard`, and `ensemble_3seed`) plus pairwise cosine similarities and top-4 left/right principal subspace overlaps.
- `weights_manifest.json`: anonymized manifest of all 12 exported `.safetensors` files (SHA-256, byte size, Frobenius norms, cosine vs `s4090`, and exact derangement/randomization metadata).

## Reproduction Commands

```bash
# Run full spectral audit + export all 12 variants
/opt/homebrew/bin/python3.11 build_spectral_and_control_deltas.py \
  --donor-dir "$DONOR_DIR" \
  --out-weights-dir "$OUT_WEIGHTS_DIR" \
  --out-report-dir .

# Run unit tests + verify exported .safetensors artifacts
C32_WEIGHTS_DIR="$OUT_WEIGHTS_DIR" \
  /opt/homebrew/bin/python3.11 test_spectral_and_control_deltas.py
```

## Donor Checkpoints Verified (Read-Only)

| Label | Filename | Role | Bytes | SHA-256 |
| --- | --- | --- | ---: | --- |
| `s4090` | `g3b_ctrl_c32_kl_best_delta.safetensors` | primary KL | 113,706,432 | `cae89f52bb93fabd632b542cf478f56c6245cbb77f6fd7cb3bde93a9c04ecc9a` |
| `s4091` | `g3b_ctrl_c32_kl_s4091_best_delta.safetensors` | primary KL | 113,706,432 | `bc3fafad064d1a659512d5777a7b7b3ca54f3375b2a3950a2cfdeaf1431a4c70` |
| `s4092` | `g3b_ctrl_c32_kl_s4092_best_delta.safetensors` | primary KL | 113,706,432 | `b0b77f1a9c73d40a2c0885b060b6335750034f135dc3afedadd63eeb544d32b4` |
| `c32_hard` | `g3b_ctrl_c32_hard_best_delta.safetensors` | optional hard CE | 113,706,432 | `9cdd91829d0363f6c467af3fd0ec869c9e7138055df5c37e1585300e40651767` |
| `c22_hard` | `g3b_ctrl_c22_hard_best_delta.safetensors` | optional hard CE | 113,706,432 | `1cb67fdca5da9155b4174f83b1f3ba720e3333cfdd40a669009b84da0f60ccc3` |

*(Exact SHA-256 values for `c32_hard` / `c22_hard` are recorded verbatim in `spectral_audit.json`.)*

## Key Spectral Findings (`float64` Exact SVD, 144 Gate Matrices)

### Donor & Ensemble Aggregate Metrics

| Checkpoint | Total `||Δ||_F` (145) | Gates `||Δ||_F` (144) | `delta_query` `||Δ||_F` (energy %) | Mean Stable Rank (`/64`) | Mean Shannon Eff. Rank | Cum. Energy `r=1 / 2 / 4 / 8 / 16 / 32` |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| `s4090` | 3.4909 | 3.4790 | 0.2887 (0.68%) | 2.762 | 15.065 | 39.83% / 50.31% / 61.98% / 73.53% / 84.03% / 93.22% |
| `s4091` | 3.9085 | 3.8951 | 0.3236 (0.69%) | 2.799 | 15.037 | 39.79% / 50.54% / 62.18% / 73.56% / 84.14% / 93.33% |
| `s4092` | 3.3985 | 3.3870 | 0.2786 (0.67%) | 2.702 | 14.521 | 40.84% / 51.35% / 63.01% / 74.27% / 84.48% / 93.36% |
| `c32_hard` | 3.5697 | 3.5582 | 0.2865 (0.64%) | 2.826 | 15.566 | 39.15% / 49.56% / 61.11% / 72.64% / 83.40% / 92.90% |
| `c22_hard` | 3.5884 | 3.5764 | 0.2931 (0.67%) | 2.803 | 15.379 | 39.32% / 49.84% / 61.36% / 72.98% / 83.70% / 93.04% |
| `ensemble_3seed` | 3.0047 | 2.9941 | 0.2514 (0.70%) | **2.546** | **12.771** | **43.11% / 54.20% / 66.06% / 77.23% / 86.94% / 94.80%** |

### `s4090` Breakdown by Projection Type (48 Matrices Each)

| Projection | Shape | Mean `||Δ||_F` | Mean `σ_1` | Mean Stable Rank | Mean Shannon Eff. Rank | Cum. Energy `r=1 / 4 / 8 / 16` |
| --- | --- | ---: | ---: | ---: | ---: | --- |
| `down_proj` | `[64, 4608]` | 0.1608 | 0.0914 | 3.439 | 18.082 | 32.67% / 58.18% / 71.05% / 82.39% |
| `forget_gate_proj` | `[2304, 64]` | 0.3369 | 0.2201 | 2.427 | 13.635 | 43.15% / 63.72% / 74.59% / 84.70% |
| `message_gate_proj` | `[2304, 64]` | 0.3354 | 0.2203 | 2.421 | 13.478 | 43.67% / 64.05% / 74.94% / 84.99% |

### Pairwise Cosine & Top-4 Principal Subspace Overlap

Subspace overlap is `||B_a[:, :4]^T B_b[:, :4]||_F^2 / 4`. Note orientation:
- For `forget_gate_proj` / `message_gate_proj` (`[2304, 64]`): `U` lies in `R^2304` (random overlap baseline `0.00174`), `V` lies in `R^64` (baseline `0.0625`).
- For `down_proj` (`[64, 4608]`): `U` lies in `R^64` (baseline `0.0625`), `V` lies in `R^4608` (baseline `0.00087`).

| Pair | Global Cos (145) | `delta_query` Cos | Mean 144 Cos `[min, max]` | Mean Top-4 `U` Overlap | Mean Top-4 `V` Overlap |
| --- | ---: | ---: | --- | ---: | ---: |
| `s4090` vs `s4091` | 0.5461 | 0.5764 | 0.5519 `[0.3987, 0.8010]` | 0.4086 | 0.7797 |
| `s4090` vs `s4092` | 0.5218 | 0.5323 | 0.5317 `[0.3584, 0.7628]` | 0.3952 | 0.7686 |
| `s4091` vs `s4092` | 0.5630 | 0.6080 | 0.5741 `[0.3595, 0.8273]` | 0.4420 | 0.7918 |
| `s4090` vs `c32_hard` | 0.5834 | 0.4950 | 0.5935 `[0.4162, 0.7257]` | 0.4496 | 0.7920 |
| `s4090` vs `c22_hard` | 0.3138 | 0.3250 | 0.3209 `[0.1121, 0.4854]` | 0.2456 | 0.7074 |

## Exported Variants (`$OUT_WEIGHTS_DIR`)

All 12 files share the exact 145-key `F32` schema (`113,706,432` bytes each, 8-byte aligned headers) with companion `.sha256` files.

| Filename | SHA-256 | `||Δ||_F` (145) | Norm Ratio vs `s4090` | Gates Energy Ratio | Cos vs `s4090` |
| --- | --- | ---: | ---: | ---: | ---: |
| `c32_s4090_svd_r1.safetensors` | `eb6a422287d9a097b6de40dd3b0731786c86ee132015ee853f141c3267689a98` | 2.2876 | 0.6553 | 0.4255 | 0.6553 |
| `c32_s4090_svd_r2.safetensors` | `c38491b7391f01568d89a32cee8865662fe72ec7732080d5c960434eb2f10db6` | 2.5363 | 0.7265 | 0.5246 | 0.7265 |
| `c32_s4090_svd_r4.safetensors` | `04fdc60792af349ca4e7796f0c28f9672b3afb4ac91ae3a8a9dfb6d16a2ea48d` | 2.7889 | 0.7989 | 0.6357 | 0.7989 |
| `c32_s4090_svd_r8.safetensors` | `627acc41816246599523acaa6c954b65079d7ffd7be451410324c5ec0ddd0aa3` | 3.0188 | 0.8648 | 0.7461 | 0.8648 |
| `c32_s4090_svd_r16.safetensors` | `788cea7eddda06e34e99648097d67b01237c0b84a65b39d5fd12a653c5f8ea27` | 3.2154 | 0.9211 | 0.8474 | 0.9211 |
| `c32_s4090_gates_only.safetensors` | `9717d45c8decc8aaac03410a0dd25f7f095ea72ed6810039182ab355343c81d7` | 3.4790 | 0.9966 | 1.0000 | 0.9966 |
| `c32_s4090_query_only.safetensors` | `119cf223502d6240fd48e37bae20b56bc58213721b64a2d3865185b1c4bb57fb` | 0.2887 | 0.0827 | 0.0000 | 0.0827 |
| `c32_s4090_up_gates_only.safetensors` | `68764606145ee8a519f79b5ab987cb1263c93630bc89608a32cbd8e58ac311fe` | 3.3078 | 0.9475 | 0.8971 | 0.9475 |
| `c32_ensemble_3seed.safetensors` | `39a6f73b6d4bed67d454ef273228cec1e342c7b5c25cf25b0d7d4416219fcac7` | 3.0047 | 0.8607 | 0.7407 | 0.8208 |
| `c32_s4090_perm_layers.safetensors` | `fa026fe897f39f3e4b6216cfcb1acdd307cb5d157102deedafebbbe05bfa65e8` | 3.4909 | 1.0000 | 1.0000 | 0.0005 |
| `c32_s4090_perm_ports.safetensors` | `67f5568b0096821ce293bbf15f7ff51616c3c15389fdced48ae147f4c2bcffa9` | 3.4909 | 1.0000 | 1.0000 | 0.0001 |
| `c32_s4090_rand_ortho_matched_svd.safetensors` | `5faff71fbceb062803419aa193738dedd46b5f6894efa628c542dc6d85e3a265` | 3.4909 | 1.0000 | 1.0000 | -0.0002 |

### Design Notes on Negative Controls & Truncation

- `svd_r*`: truncates all 144 `MessageGate` matrices in `float64` to exact rank `r`; `delta_query` `[12, 4, 2304]` is kept exact so the rank sweep isolates the 28.31M-parameter gate matrices.
- `perm_layers` (`seed=4090`): derangement over layers `6..17` (zero fixed points), applied consistently to both `MessageGate` and `delta_query[li]`.
- `perm_ports` (`seed=4091`): independent per-layer derangement over `(q, k, v, mlp)` (zero fixed points per layer), applied consistently to both `MessageGate` and `delta_query[li, port]`.
- `rand_ortho_matched_svd` (`seed=4092`): Haar-random orthonormal singular frames via QR with Mezzadri sign-fix applied to all 144 gate matrices and per-layer `delta_query[li]` (`[4, 2304]`), preserving exact `float64` singular value spectra (`max_gate_sv_rel_err=6.68e-10`, `max_delta_query_layer_sv_rel_err=1.06e-9` after `F32` cast).

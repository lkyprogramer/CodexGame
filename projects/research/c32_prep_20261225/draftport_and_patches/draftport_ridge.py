#!/usr/bin/env python3
"""Closed-form DraftPort ridge alignment solver for DFlash2 (R2 -> R3).

Implements streaming FP64 sufficient statistics with fail-closed token-ID
alignment guards, three exact FP64 Cholesky solvers (uncentered B0, W0-anchored
B0, and centered affine B1), dev lambda-grid evaluation (including post-RMSNorm
cosine matching dflash2.rs), and an 81-key BF16 safetensors exporter that keeps
all non-target tensors byte-for-byte identical.

No external safetensors package is required; safetensors I/O uses stdlib
struct/json plus numpy/torch.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass, asdict
import hashlib
import json
import math
import pathlib
import struct
from typing import Iterable, Mapping, Sequence

import numpy as np
import torch


DEFAULT_D_IN = 9216
DEFAULT_D_OUT = 2304
DEFAULT_FC_KEY = "fc.weight"
DEFAULT_RMS_EPS = 1e-6


def _to_f64_cpu_np(arr: np.ndarray | torch.Tensor, name: str) -> np.ndarray:
    if isinstance(arr, torch.Tensor):
        out = arr.detach().to(device="cpu", dtype=torch.float64).numpy()
    else:
        out = np.asarray(arr, dtype=np.float64)
    if not np.all(np.isfinite(out)):
        raise ValueError(f"{name} contains NaN or Inf values")
    return np.ascontiguousarray(out)


def _to_int64_1d(ids: Sequence[int] | np.ndarray | torch.Tensor, name: str) -> np.ndarray:
    if isinstance(ids, torch.Tensor):
        t = ids.detach().cpu()
        if t.dtype == torch.bool or t.is_floating_point() or t.is_complex():
            raise ValueError(f"{name} must have integer dtype, got {t.dtype}")
        arr = t.numpy()
    else:
        raw = np.asarray(ids)
        if raw.dtype == np.bool_ or not np.issubdtype(raw.dtype, np.integer):
            raise ValueError(f"{name} must have integer dtype, got {raw.dtype}")
        arr = raw
    if arr.ndim != 1:
        raise ValueError(f"{name} must be 1D, got shape {arr.shape}")
    return arr.astype(np.int64, copy=False)


def f32_to_bf16_u16(x: np.ndarray) -> np.ndarray:
    """Round-to-nearest-even FP32 -> BF16 conversion returning uint16 bits."""
    f32 = np.ascontiguousarray(x, dtype=np.float32)
    if not np.all(np.isfinite(f32)):
        raise ValueError("Cannot convert non-finite FP32 array to BF16")
    bits = f32.view(np.uint32)
    lsb = (bits >> np.uint32(16)) & np.uint32(1)
    rounding_bias = np.uint32(0x7FFF) + lsb
    bf16 = ((bits + rounding_bias) >> np.uint32(16)).astype(np.uint16)
    return bf16


def bf16_u16_to_f32(bits: np.ndarray) -> np.ndarray:
    """Exact BF16 uint16 bits -> FP32 numpy array."""
    u16 = np.ascontiguousarray(bits, dtype=np.uint16)
    return (u16.astype(np.uint32) << np.uint32(16)).view(np.float32)


def _cholesky_solve_f64(gram: np.ndarray, rhs: np.ndarray) -> tuple[np.ndarray, dict]:
    """Solve symmetric positive-definite system gram @ X = rhs in FP64 via Cholesky.

    Uses torch.linalg.cholesky_ex + torch.cholesky_solve on CPU float64 for
    LAPACK dpotrf/dpotrs precision and speed with no extra dependencies.
    """
    a_np = np.ascontiguousarray(0.5 * (gram + gram.T), dtype=np.float64)
    b_np = np.ascontiguousarray(rhs, dtype=np.float64)
    if not np.all(np.isfinite(a_np)) or not np.all(np.isfinite(b_np)):
        raise ValueError("Non-finite entries in normal equations")

    a_t = torch.from_numpy(a_np)
    b_t = torch.from_numpy(b_np)
    chol, info = torch.linalg.cholesky_ex(a_t, upper=False)
    info_val = int(info.item())
    if info_val != 0:
        raise np.linalg.LinAlgError(
            f"Normal matrix is not positive definite (dpotrf info={info_val})"
        )
    sol_t = torch.cholesky_solve(b_t, chol, upper=False)
    sol_np = sol_t.numpy()
    if not np.all(np.isfinite(sol_np)):
        raise np.linalg.LinAlgError("Cholesky solve produced non-finite solution")

    resid = a_np @ sol_np - b_np
    rhs_norm = float(np.linalg.norm(b_np))
    rel_resid = float(np.linalg.norm(resid) / max(rhs_norm, 1e-30))
    diag = np.diag(a_np)
    chol_diag = np.diag(chol.numpy())
    diag_info = dict(
        rel_residual=rel_resid,
        gram_diag_min=float(diag.min()),
        gram_diag_max=float(diag.max()),
        chol_diag_min=float(chol_diag.min()),
        chol_diag_max=float(chol_diag.max()),
        approx_chol_cond=float((chol_diag.max() / max(chol_diag.min(), 1e-300)) ** 2),
    )
    return sol_np, diag_info


class StreamingRidgeStats:
    """Streaming FP64 sufficient statistics for paired DraftPort regression.

    Tracks:
      - n: total number of paired token rows
      - sum_x [D]: sum of R2 concatenated tap features
      - sum_z [H]: sum of R3 projected pre-norm targets Z = Y W_c^T
      - sum_xx [D, D]: uncentered Gram matrix X^T X
      - sum_zx [H, D]: uncentered cross-moment Z^T X
      - sum_zz_norm2: scalar ||Z||_F^2 for exact train MSE / R^2 without re-reading shards
    """

    def __init__(self, d_in: int = DEFAULT_D_IN, d_out: int = DEFAULT_D_OUT):
        if d_in <= 0 or d_out <= 0:
            raise ValueError(f"Dimensions must be positive, got d_in={d_in}, d_out={d_out}")
        self.d_in = int(d_in)
        self.d_out = int(d_out)
        self.n = 0
        self.sum_x = np.zeros(self.d_in, dtype=np.float64)
        self.sum_z = np.zeros(self.d_out, dtype=np.float64)
        self.sum_xx = np.zeros((self.d_in, self.d_in), dtype=np.float64)
        self.sum_zx = np.zeros((self.d_out, self.d_in), dtype=np.float64)
        self.sum_zz_norm2 = 0.0

    def update_paired_batch(
        self,
        x: np.ndarray | torch.Tensor,
        z: np.ndarray | torch.Tensor,
        r2_token_ids: Sequence[int] | np.ndarray | torch.Tensor,
        r3_token_ids: Sequence[int] | np.ndarray | torch.Tensor,
    ) -> None:
        """Accumulate a paired batch after fail-closed token-ID and finite checks."""
        ids2 = _to_int64_1d(r2_token_ids, "r2_token_ids")
        ids3 = _to_int64_1d(r3_token_ids, "r3_token_ids")
        if ids2.shape != ids3.shape or not np.array_equal(ids2, ids3):
            if ids2.shape != ids3.shape:
                raise ValueError(
                    f"Token ID length mismatch: r2={ids2.shape[0]} vs r3={ids3.shape[0]}"
                )
            bad = np.flatnonzero(ids2 != ids3)
            first = int(bad[0])
            raise ValueError(
                f"Token ID mismatch between R2 and R3 trajectories at {len(bad)} positions "
                f"(first idx={first}: r2={int(ids2[first])} vs r3={int(ids3[first])})"
            )

        x64 = _to_f64_cpu_np(x, "x")
        z64 = _to_f64_cpu_np(z, "z")
        if x64.ndim != 2 or z64.ndim != 2:
            raise ValueError(f"Expected 2D x and z, got x={x64.shape}, z={z64.shape}")
        if x64.shape[0] == 0:
            raise ValueError("Empty batch is not allowed")
        if x64.shape[0] != z64.shape[0] or x64.shape[0] != ids2.shape[0]:
            raise ValueError(
                f"Batch row mismatch: x={x64.shape[0]}, z={z64.shape[0]}, ids={ids2.shape[0]}"
            )
        if x64.shape[1] != self.d_in or z64.shape[1] != self.d_out:
            raise ValueError(
                f"Feature dim mismatch: expected x={self.d_in}, z={self.d_out}, "
                f"got x={x64.shape[1]}, z={z64.shape[1]}"
            )

        self.n += int(x64.shape[0])
        self.sum_x += x64.sum(axis=0)
        self.sum_z += z64.sum(axis=0)
        self.sum_xx += x64.T @ x64
        self.sum_zx += z64.T @ x64
        self.sum_zz_norm2 += float(np.sum(z64 * z64))

    def merge(self, other: "StreamingRidgeStats") -> "StreamingRidgeStats":
        """Associatively combine two compatible sufficient-statistics accumulators."""
        if not isinstance(other, StreamingRidgeStats):
            raise TypeError(f"Expected StreamingRidgeStats, got {type(other).__name__}")
        if self.d_in != other.d_in or self.d_out != other.d_out:
            raise ValueError(
                f"Incompatible dimensions for merge: "
                f"({self.d_in}, {self.d_out}) vs ({other.d_in}, {other.d_out})"
            )
        out = StreamingRidgeStats(self.d_in, self.d_out)
        out.n = self.n + other.n
        out.sum_x = self.sum_x + other.sum_x
        out.sum_z = self.sum_z + other.sum_z
        out.sum_xx = self.sum_xx + other.sum_xx
        out.sum_zx = self.sum_zx + other.sum_zx
        out.sum_zz_norm2 = float(self.sum_zz_norm2 + other.sum_zz_norm2)
        if (
            not np.all(np.isfinite(out.sum_x))
            or not np.all(np.isfinite(out.sum_z))
            or not np.all(np.isfinite(out.sum_xx))
            or not np.all(np.isfinite(out.sum_zx))
            or not math.isfinite(out.sum_zz_norm2)
        ):
            raise ValueError("Merged statistics contain NaN or Inf")
        return out

    def save_npz(self, path: str | pathlib.Path) -> None:
        dst = pathlib.Path(path)
        dst.parent.mkdir(parents=True, exist_ok=True)
        np.savez(
            dst,
            n=np.array(self.n, dtype=np.int64),
            d_in=np.array(self.d_in, dtype=np.int64),
            d_out=np.array(self.d_out, dtype=np.int64),
            sum_x=self.sum_x,
            sum_z=self.sum_z,
            sum_xx=self.sum_xx,
            sum_zx=self.sum_zx,
            sum_zz_norm2=np.array(self.sum_zz_norm2, dtype=np.float64),
        )

    @classmethod
    def load_npz(cls, path: str | pathlib.Path) -> "StreamingRidgeStats":
        with np.load(path, allow_pickle=False) as data:
            d_in = int(data["d_in"])
            d_out = int(data["d_out"])
            stats = cls(d_in=d_in, d_out=d_out)
            stats.n = int(data["n"])
            stats.sum_x = np.ascontiguousarray(data["sum_x"], dtype=np.float64)
            stats.sum_z = np.ascontiguousarray(data["sum_z"], dtype=np.float64)
            stats.sum_xx = np.ascontiguousarray(data["sum_xx"], dtype=np.float64)
            stats.sum_zx = np.ascontiguousarray(data["sum_zx"], dtype=np.float64)
            stats.sum_zz_norm2 = float(data["sum_zz_norm2"])
        if stats.sum_x.shape != (stats.d_in,) or stats.sum_z.shape != (stats.d_out,):
            raise ValueError("Loaded sum_x/sum_z shape mismatch")
        if stats.sum_xx.shape != (stats.d_in, stats.d_in):
            raise ValueError("Loaded sum_xx shape mismatch")
        if stats.sum_zx.shape != (stats.d_out, stats.d_in):
            raise ValueError("Loaded sum_zx shape mismatch")
        if stats.n < 0 or not math.isfinite(stats.sum_zz_norm2):
            raise ValueError("Loaded invalid scalar statistics")
        return stats

    def train_metrics(self, w: np.ndarray, b: np.ndarray | None = None) -> dict:
        """Compute exact training pre-norm MSE and R^2 from sufficient statistics alone."""
        if self.n <= 0:
            raise ValueError("Cannot compute train metrics with n == 0")
        w64 = _to_f64_cpu_np(w, "W")
        if w64.shape != (self.d_out, self.d_in):
            raise ValueError(f"Expected W shape {(self.d_out, self.d_in)}, got {w64.shape}")
        sse = float(
            np.sum(w64 * (w64 @ self.sum_xx))
            - 2.0 * np.sum(w64 * self.sum_zx)
            + self.sum_zz_norm2
        )
        if b is not None:
            b64 = _to_f64_cpu_np(b, "b")
            if b64.shape != (self.d_out,):
                raise ValueError(f"Expected b shape {(self.d_out,)}, got {b64.shape}")
            sse += float(
                2.0 * np.dot(b64, w64 @ self.sum_x - self.sum_z)
                + self.n * np.dot(b64, b64)
            )
        sse = max(0.0, sse)
        mse = sse / float(self.n * self.d_out)
        sst = float(self.sum_zz_norm2 - np.dot(self.sum_z, self.sum_z) / float(self.n))
        r2 = float(1.0 - sse / sst) if sst > 1e-30 else 0.0
        return dict(train_pre_norm_mse=mse, train_pre_norm_r2=r2, train_sse=sse, train_sst=sst)


@dataclass
class RidgeSolution:
    solver: str
    lam: float
    lam_eff: float
    n: int
    d_in: int
    d_out: int
    weight: np.ndarray
    bias: np.ndarray | None
    diagnostics: dict

    def metadata(self) -> dict:
        d = dict(
            solver=self.solver,
            lam=self.lam,
            lam_eff=self.lam_eff,
            n=self.n,
            d_in=self.d_in,
            d_out=self.d_out,
            has_bias=self.bias is not None,
            weight_frob=float(np.linalg.norm(self.weight)),
            bias_l2=float(np.linalg.norm(self.bias)) if self.bias is not None else 0.0,
            diagnostics=self.diagnostics,
        )
        return d


def _validate_solver_inputs(stats: StreamingRidgeStats, lam: float) -> float:
    if stats.n <= 0:
        raise ValueError("StreamingRidgeStats is empty (n == 0)")
    lam_f = float(lam)
    if not math.isfinite(lam_f) or lam_f < 0.0:
        raise ValueError(f"lam must be finite and >= 0, got {lam}")
    return lam_f


def solve_b0_ridge(stats: StreamingRidgeStats, lam: float) -> RidgeSolution:
    """Uncentered bias-free ridge: min_W (1/N)||X W^T - Z||_F^2 + lam ||W||_F^2."""
    lam_f = _validate_solver_inputs(stats, lam)
    inv_n = 1.0 / float(stats.n)
    gram = stats.sum_xx * inv_n
    gram[np.diag_indices(stats.d_in)] += lam_f
    rhs = (stats.sum_zx * inv_n).T  # [D, H]
    w_t, diag = _cholesky_solve_f64(gram, rhs)
    w = np.ascontiguousarray(w_t.T, dtype=np.float64)
    return RidgeSolution(
        solver="b0_ridge",
        lam=lam_f,
        lam_eff=float(stats.n) * lam_f,
        n=stats.n,
        d_in=stats.d_in,
        d_out=stats.d_out,
        weight=w,
        bias=None,
        diagnostics=diag,
    )


def solve_b0_anchored(
    stats: StreamingRidgeStats, w0: np.ndarray | torch.Tensor, lam: float
) -> RidgeSolution:
    """Bias-free W0-anchored ridge: min_W (1/N)||X W^T - Z||_F^2 + lam ||W - W0||_F^2."""
    lam_f = _validate_solver_inputs(stats, lam)
    w0_64 = _to_f64_cpu_np(w0, "W0")
    if w0_64.shape != (stats.d_out, stats.d_in):
        raise ValueError(
            f"Expected W0 shape {(stats.d_out, stats.d_in)}, got {w0_64.shape}"
        )
    inv_n = 1.0 / float(stats.n)
    gram = stats.sum_xx * inv_n
    gram[np.diag_indices(stats.d_in)] += lam_f
    rhs = (stats.sum_zx * inv_n).T + lam_f * w0_64.T  # [D, H]
    w_t, diag = _cholesky_solve_f64(gram, rhs)
    w = np.ascontiguousarray(w_t.T, dtype=np.float64)
    diag["delta_frob"] = float(np.linalg.norm(w - w0_64))
    return RidgeSolution(
        solver="b0_anchored",
        lam=lam_f,
        lam_eff=float(stats.n) * lam_f,
        n=stats.n,
        d_in=stats.d_in,
        d_out=stats.d_out,
        weight=w,
        bias=None,
        diagnostics=diag,
    )


def solve_b1_affine(stats: StreamingRidgeStats, lam: float) -> RidgeSolution:
    """Centered affine ridge solving (W, b) via covariance Sigma_xx, Sigma_zx."""
    lam_f = _validate_solver_inputs(stats, lam)
    inv_n = 1.0 / float(stats.n)
    mu_x = stats.sum_x * inv_n
    mu_z = stats.sum_z * inv_n
    cov_xx = stats.sum_xx * inv_n - np.outer(mu_x, mu_x)
    cov_xx = 0.5 * (cov_xx + cov_xx.T)
    cov_xx[np.diag_indices(stats.d_in)] += lam_f
    cov_zx = stats.sum_zx * inv_n - np.outer(mu_z, mu_x)
    rhs = cov_zx.T  # [D, H]
    w_t, diag = _cholesky_solve_f64(cov_xx, rhs)
    w = np.ascontiguousarray(w_t.T, dtype=np.float64)
    b = np.ascontiguousarray(mu_z - w @ mu_x, dtype=np.float64)
    return RidgeSolution(
        solver="b1_affine",
        lam=lam_f,
        lam_eff=float(stats.n) * lam_f,
        n=stats.n,
        d_in=stats.d_in,
        d_out=stats.d_out,
        weight=w,
        bias=b,
        diagnostics=diag,
    )


def _rmsnorm_f64(x: np.ndarray, weight: np.ndarray | None, eps: float) -> np.ndarray:
    rms_inv = 1.0 / np.sqrt(np.mean(x * x, axis=-1, keepdims=True) + float(eps))
    y = x * rms_inv
    if weight is not None:
        y = y * weight
    return y


def _mean_cosine_f64(a: np.ndarray, b: np.ndarray) -> float:
    na = np.linalg.norm(a, axis=-1)
    nb = np.linalg.norm(b, axis=-1)
    denom = np.maximum(na * nb, 1e-30)
    cos = np.sum(a * b, axis=-1) / denom
    return float(np.mean(cos))


def evaluate_projection(
    w: np.ndarray | torch.Tensor,
    b: np.ndarray | torch.Tensor | None,
    x_dev: np.ndarray | torch.Tensor,
    z_dev: np.ndarray | torch.Tensor,
    rms_weight: np.ndarray | torch.Tensor | None = None,
    eps: float = DEFAULT_RMS_EPS,
) -> dict:
    """Evaluate projection quality before and after DFlash2 hidden_norm (RMSNorm)."""
    w64 = _to_f64_cpu_np(w, "W")
    x64 = _to_f64_cpu_np(x_dev, "X_dev")
    z64 = _to_f64_cpu_np(z_dev, "Z_dev")
    if x64.ndim != 2 or z64.ndim != 2 or x64.shape[0] != z64.shape[0]:
        raise ValueError(f"Invalid dev shapes: X_dev={x64.shape}, Z_dev={z64.shape}")
    if x64.shape[0] == 0:
        raise ValueError("Dev set is empty")
    if w64.shape != (z64.shape[1], x64.shape[1]):
        raise ValueError(
            f"W shape {w64.shape} incompatible with X_dev={x64.shape}, Z_dev={z64.shape}"
        )

    pred = x64 @ w64.T
    if b is not None:
        b64 = _to_f64_cpu_np(b, "b")
        if b64.shape != (z64.shape[1],):
            raise ValueError(f"Expected b shape {(z64.shape[1],)}, got {b64.shape}")
        pred = pred + b64

    diff = pred - z64
    mse = float(np.mean(diff * diff))
    sse = float(np.sum(diff * diff))
    z_centered = z64 - np.mean(z64, axis=0, keepdims=True)
    sst = float(np.sum(z_centered * z_centered))
    r2 = float(1.0 - sse / sst) if sst > 1e-30 else 0.0
    pre_cos = _mean_cosine_f64(pred, z64)

    rw64 = None
    if rms_weight is not None:
        rw64 = _to_f64_cpu_np(rms_weight, "rms_weight")
        if rw64.shape != (z64.shape[1],):
            raise ValueError(
                f"Expected rms_weight shape {(z64.shape[1],)}, got {rw64.shape}"
            )
    pred_n = _rmsnorm_f64(pred, rw64, eps=eps)
    z_n = _rmsnorm_f64(z64, rw64, eps=eps)
    post_cos = _mean_cosine_f64(pred_n, z_n)

    return dict(
        n_dev=int(x64.shape[0]),
        pre_norm_mse=mse,
        pre_norm_r2=r2,
        pre_norm_cos=pre_cos,
        post_rmsnorm_cos=post_cos,
    )


def evaluate_lambda_grid(
    stats: StreamingRidgeStats,
    x_dev: np.ndarray | torch.Tensor,
    z_dev: np.ndarray | torch.Tensor,
    lambdas: Iterable[float],
    w0: np.ndarray | torch.Tensor | None = None,
    rms_weight: np.ndarray | torch.Tensor | None = None,
    eps: float = DEFAULT_RMS_EPS,
    solvers: Sequence[str] = ("b0_ridge", "b0_anchored", "b1_affine"),
    select_by: str = "post_rmsnorm_cos",
) -> tuple[list[dict], RidgeSolution]:
    """Sweep lambda grid across selected solvers and return (records, best_solution)."""
    if select_by not in ("post_rmsnorm_cos", "pre_norm_cos", "pre_norm_mse", "pre_norm_r2"):
        raise ValueError(f"Unsupported select_by metric: {select_by}")
    higher_is_better = select_by != "pre_norm_mse"

    records: list[dict] = []
    best_sol: RidgeSolution | None = None
    best_score: float | None = None

    for solver in solvers:
        if solver == "b0_anchored" and w0 is None:
            raise ValueError("w0 is required for solver 'b0_anchored'")
        for lam in lambdas:
            if solver == "b0_ridge":
                sol = solve_b0_ridge(stats, lam)
            elif solver == "b0_anchored":
                sol = solve_b0_anchored(stats, w0, lam)
            elif solver == "b1_affine":
                sol = solve_b1_affine(stats, lam)
            else:
                raise ValueError(f"Unknown solver: {solver}")

            tr_m = stats.train_metrics(sol.weight, sol.bias)
            dv_m = evaluate_projection(
                sol.weight, sol.bias, x_dev, z_dev, rms_weight=rms_weight, eps=eps
            )
            rec = {**sol.metadata(), **tr_m, **dv_m}
            records.append(rec)
            score = float(dv_m[select_by])
            if best_score is None or (
                score > best_score if higher_is_better else score < best_score
            ):
                best_score = score
                best_sol = sol

    if best_sol is None:
        raise ValueError("Lambda grid produced no solutions")
    return records, best_sol


def read_safetensors_header(path: str | pathlib.Path) -> tuple[dict, int]:
    """Read safetensors JSON header and return (header_dict, data_start_offset)."""
    p = pathlib.Path(path)
    with p.open("rb") as f:
        len_bytes = f.read(8)
        if len(len_bytes) != 8:
            raise ValueError("Truncated safetensors file (missing 8-byte header length)")
        (header_len,) = struct.unpack("<Q", len_bytes)
        header_bytes = f.read(header_len)
        if len(header_bytes) != header_len:
            raise ValueError("Truncated safetensors file (incomplete JSON header)")
    header = json.loads(header_bytes.decode("utf-8"))
    if not isinstance(header, dict):
        raise ValueError("Safetensors header must be a JSON object")
    return header, 8 + header_len


def read_safetensors_tensor_f32(
    path: str | pathlib.Path, key: str
) -> tuple[np.ndarray, dict]:
    """Read a single BF16/F16/F32 tensor from safetensors as float32 numpy array."""
    header, data_start = read_safetensors_header(path)
    if key not in header or key == "__metadata__":
        raise KeyError(f"Tensor {key!r} not found in safetensors header")
    info = header[key]
    dtype = info["dtype"]
    shape = tuple(int(s) for s in info["shape"])
    start, end = int(info["data_offsets"][0]), int(info["data_offsets"][1])
    with pathlib.Path(path).open("rb") as f:
        f.seek(data_start + start)
        raw = f.read(end - start)
    if len(raw) != end - start:
        raise ValueError(f"Truncated payload for tensor {key!r}")

    if dtype == "BF16":
        u16 = np.frombuffer(raw, dtype="<u2")
        arr = bf16_u16_to_f32(u16)
    elif dtype == "F32":
        arr = np.frombuffer(raw, dtype="<f4").copy()
    elif dtype == "F16":
        arr = np.frombuffer(raw, dtype="<f2").astype(np.float32)
    else:
        raise ValueError(f"Unsupported dtype {dtype!r} for tensor {key!r}")
    return arr.reshape(shape), info


def _sha256_file(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            chunk = f.read(1 << 20)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def export_patched_dflash2_safetensors(
    src_safetensors: str | pathlib.Path,
    dst_safetensors: str | pathlib.Path,
    new_fc_weight_f32: np.ndarray | torch.Tensor,
    fc_key: str = DEFAULT_FC_KEY,
    expected_shape: tuple[int, int] | None = (DEFAULT_D_OUT, DEFAULT_D_IN),
    expected_total_keys: int | None = 81,
    receipt_path: str | pathlib.Path | None = None,
) -> dict:
    """Replace fc.weight in a BF16 DFlash2 safetensors file and verify all other keys.

    All tensors other than `fc_key` are copied verbatim byte-for-byte, and each
    untouched tensor's SHA-256 digest is verified against the source file.
    """
    src_path = pathlib.Path(src_safetensors)
    dst_path = pathlib.Path(dst_safetensors)
    if src_path.resolve() == dst_path.resolve():
        raise ValueError("dst_safetensors must differ from src_safetensors")

    header, src_data_start = read_safetensors_header(src_path)
    tensor_keys = [k for k in header.keys() if k != "__metadata__"]
    if expected_total_keys is not None and len(tensor_keys) != expected_total_keys:
        raise ValueError(
            f"Expected {expected_total_keys} tensor keys, found {len(tensor_keys)}"
        )
    if fc_key not in header or fc_key == "__metadata__":
        raise KeyError(f"Target key {fc_key!r} missing from safetensors file")

    fc_info = header[fc_key]
    src_dtype = fc_info["dtype"]
    src_shape = tuple(int(s) for s in fc_info["shape"])
    if src_dtype != "BF16":
        raise ValueError(f"Expected {fc_key!r} dtype BF16, got {src_dtype!r}")
    if expected_shape is not None and src_shape != tuple(expected_shape):
        raise ValueError(
            f"Expected {fc_key!r} shape {tuple(expected_shape)}, got {src_shape}"
        )

    w_np = _to_f64_cpu_np(new_fc_weight_f32, "new_fc_weight_f32").astype(np.float32)
    if w_np.shape != src_shape:
        raise ValueError(
            f"Replacement weight shape {w_np.shape} does not match source {src_shape}"
        )
    new_bf16_bytes = np.ascontiguousarray(f32_to_bf16_u16(w_np), dtype="<u2").tobytes()
    expected_nbytes = int(np.prod(src_shape)) * 2
    if len(new_bf16_bytes) != expected_nbytes:
        raise ValueError("Internal error: BF16 payload size mismatch")

    src_ordered = sorted(
        tensor_keys, key=lambda k: (int(header[k]["data_offsets"][0]), k)
    )
    new_header: dict = {}
    if "__metadata__" in header:
        new_header["__metadata__"] = header["__metadata__"]

    cursor = 0
    for k in src_ordered:
        info = header[k]
        s0, s1 = int(info["data_offsets"][0]), int(info["data_offsets"][1])
        nbytes = len(new_bf16_bytes) if k == fc_key else (s1 - s0)
        new_header[k] = dict(
            dtype=info["dtype"],
            shape=list(info["shape"]),
            data_offsets=[cursor, cursor + nbytes],
        )
        cursor += nbytes

    header_json = json.dumps(new_header, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    pad = (8 - (len(header_json) % 8)) % 8
    header_json += b" " * pad

    dst_path.parent.mkdir(parents=True, exist_ok=True)
    untouched_src_sha: dict[str, str] = {}
    old_fc_f32: np.ndarray | None = None

    with src_path.open("rb") as fsrc, dst_path.open("wb") as fdst:
        fdst.write(struct.pack("<Q", len(header_json)))
        fdst.write(header_json)
        for k in src_ordered:
            s0, s1 = int(header[k]["data_offsets"][0]), int(header[k]["data_offsets"][1])
            fsrc.seek(src_data_start + s0)
            orig_bytes = fsrc.read(s1 - s0)
            if len(orig_bytes) != s1 - s0:
                raise ValueError(f"Short read on tensor {k!r} from source")
            if k == fc_key:
                old_fc_f32 = bf16_u16_to_f32(np.frombuffer(orig_bytes, dtype="<u2")).reshape(
                    src_shape
                )
                fdst.write(new_bf16_bytes)
            else:
                untouched_src_sha[k] = hashlib.sha256(orig_bytes).hexdigest()
                fdst.write(orig_bytes)

    # Re-read destination file and verify every untouched tensor SHA-256 and new fc payload.
    dst_header, dst_data_start = read_safetensors_header(dst_path)
    dst_keys = sorted(k for k in dst_header.keys() if k != "__metadata__")
    if dst_keys != sorted(tensor_keys):
        raise ValueError("Destination safetensors key set differs from source")

    untouched_verified = 0
    with dst_path.open("rb") as fdst:
        for k in dst_keys:
            d0, d1 = int(dst_header[k]["data_offsets"][0]), int(dst_header[k]["data_offsets"][1])
            fdst.seek(dst_data_start + d0)
            got = fdst.read(d1 - d0)
            if k == fc_key:
                if got != new_bf16_bytes:
                    raise ValueError(f"Verification failed for patched key {fc_key!r}")
            else:
                got_sha = hashlib.sha256(got).hexdigest()
                if got_sha != untouched_src_sha[k]:
                    raise ValueError(f"SHA-256 mismatch on untouched tensor {k!r}")
                untouched_verified += 1

    new_fc_roundtrip = bf16_u16_to_f32(np.frombuffer(new_bf16_bytes, dtype="<u2")).reshape(
        src_shape
    )
    assert old_fc_f32 is not None
    diff = new_fc_roundtrip.astype(np.float64) - old_fc_f32.astype(np.float64)
    receipt = dict(
        schema="draftport_patch_receipt_v1",
        src_name=src_path.name,
        dst_name=dst_path.name,
        src_sha256=_sha256_file(src_path),
        dst_sha256=_sha256_file(dst_path),
        fc_key=fc_key,
        fc_dtype="BF16",
        fc_shape=list(src_shape),
        total_tensor_keys=len(tensor_keys),
        untouched_keys_verified=untouched_verified,
        old_fc_frob=float(np.linalg.norm(old_fc_f32.astype(np.float64))),
        new_fc_frob=float(np.linalg.norm(new_fc_roundtrip.astype(np.float64))),
        delta_fc_frob=float(np.linalg.norm(diff)),
        delta_fc_max_abs=float(np.max(np.abs(diff))),
        bf16_quant_rmse=float(
            np.sqrt(np.mean((new_fc_roundtrip.astype(np.float64) - w_np.astype(np.float64)) ** 2))
        ),
    )
    if receipt_path is not None:
        rp = pathlib.Path(receipt_path)
        rp.parent.mkdir(parents=True, exist_ok=True)
        rp.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return receipt


def _cli() -> None:
    ap = argparse.ArgumentParser(description="DraftPort FP64 ridge solver & safetensors exporter")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_eval = sub.add_parser("eval-grid", help="Solve lambda grid from saved stats npz + dev npz")
    p_eval.add_argument("--stats", required=True, help="Path to StreamingRidgeStats .npz file")
    p_eval.add_argument("--dev-npz", required=True, help="Path to dev .npz with X_dev, Z_dev")
    p_eval.add_argument("--src-safetensors", default=None, help="Optional DFlash2 model.safetensors for W0/hidden_norm")
    p_eval.add_argument("--fc-key", default=DEFAULT_FC_KEY)
    p_eval.add_argument("--rms-key", default="hidden_norm.weight")
    p_eval.add_argument("--lambdas", default="1e-4,1e-3,1e-2,1e-1,1.0,10.0")
    p_eval.add_argument("--solvers", default="b0_ridge,b0_anchored,b1_affine")
    p_eval.add_argument("--select-by", default="post_rmsnorm_cos")
    p_eval.add_argument("--out-json", required=True)
    p_eval.add_argument("--out-weight-npy", default=None)

    p_exp = sub.add_parser("export-safetensors", help="Patch fc.weight into BF16 DFlash2 safetensors")
    p_exp.add_argument("--src-safetensors", required=True)
    p_exp.add_argument("--dst-safetensors", required=True)
    p_exp.add_argument("--weight-npy", required=True)
    p_exp.add_argument("--fc-key", default=DEFAULT_FC_KEY)
    p_exp.add_argument("--expected-keys", type=int, default=81)
    p_exp.add_argument("--receipt", default=None)

    args = ap.parse_args()
    if args.cmd == "eval-grid":
        stats = StreamingRidgeStats.load_npz(args.stats)
        with np.load(args.dev_npz, allow_pickle=False) as dev:
            x_dev = dev["X_dev"]
            z_dev = dev["Z_dev"]
        w0 = None
        rms_w = None
        if args.src_safetensors:
            w0, _ = read_safetensors_tensor_f32(args.src_safetensors, args.fc_key)
            rms_w, _ = read_safetensors_tensor_f32(args.src_safetensors, args.rms_key)
        lams = [float(s) for s in args.lambdas.split(",") if s.strip()]
        solvers = [s.strip() for s in args.solvers.split(",") if s.strip()]
        records, best = evaluate_lambda_grid(
            stats,
            x_dev,
            z_dev,
            lams,
            w0=w0,
            rms_weight=rms_w,
            solvers=solvers,
            select_by=args.select_by,
        )
        out_path = pathlib.Path(args.out_json)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(
            json.dumps(dict(best=best.metadata(), records=records), indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        if args.out_weight_npy:
            np.save(args.out_weight_npy, best.weight.astype(np.float32))
    elif args.cmd == "export-safetensors":
        w = np.load(args.weight_npy, allow_pickle=False)
        receipt = export_patched_dflash2_safetensors(
            args.src_safetensors,
            args.dst_safetensors,
            w,
            fc_key=args.fc_key,
            expected_shape=tuple(w.shape) if args.expected_keys != 81 else (DEFAULT_D_OUT, DEFAULT_D_IN),
            expected_total_keys=args.expected_keys,
            receipt_path=args.receipt,
        )
        print(json.dumps(receipt, indent=2, sort_keys=True))


if __name__ == "__main__":
    _cli()

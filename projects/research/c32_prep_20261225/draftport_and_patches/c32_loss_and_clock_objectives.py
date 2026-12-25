#!/usr/bin/env python3
"""Equal-clock distillation objectives and LR schedule for C22 / C32 training.

Drop-in standalone PyTorch module matching the `g3_teachers_B.json.gz` row schema:
  row[depth] = {"top64_ids": list[int], "top64_lps": list[float], ...}
where `top64_lps` are full-vocab log_softmax probabilities for the top-K tokens.

Objectives implemented:
  1. `c32_kl`: exact historical R3 top-64 renormalized KL loss.
  2. `c22_kl`: exact matched same-depth R2 top-64 renormalized KL loss (H1 control).
  3. `c32_kl_tail` / `c22_kl_tail`: proper 65-bucket full-mass KL divergence
     over the top-64 tokens plus the complement tail bucket (eliminating mass
     inflation bias while remaining strictly >= 0 and reaching 0 iff both the
     conditional top-64 distribution and total top-64 mass match).
  4. `r2_temp_matched_kl`: R2 top-64 soft teacher scaled by temperature factor
     beta* fitted on `train` ONLY to match R3's mean conditional top-64 entropy.
"""

from __future__ import annotations

from dataclasses import dataclass
import gzip
import hashlib
import json
import math
import pathlib
from typing import Any, Mapping, Sequence

import torch
import torch.nn.functional as F


SUPPORTED_OBJECTIVES = (
    "c32_kl",
    "c22_kl",
    "c32_kl_tail",
    "c22_kl_tail",
    "r2_temp_matched_kl",
)


def load_teacher_rows(
    path: str | pathlib.Path, sha256_path: str | pathlib.Path | None = None
) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    """Load `g3_teachers_*.json.gz` and optionally verify its companion `.sha256`."""
    p = pathlib.Path(path)
    raw = p.read_bytes()
    if sha256_path is not None:
        exp = pathlib.Path(sha256_path).read_text(encoding="utf-8").strip().split()[0]
        got = hashlib.sha256(raw).hexdigest()
        if got != exp:
            raise ValueError(f"Teacher SHA-256 mismatch: expected {exp}, got {got}")
    payload = json.loads(gzip.decompress(raw))
    by_id = {r["case_id"]: r for r in payload["rows"]}
    return payload, by_id


def _extract_topk(
    teacher_row: Mapping[str, Any], depth: str, vocab_size: int, device: torch.device
) -> tuple[torch.Tensor, torch.Tensor]:
    if depth not in teacher_row:
        raise KeyError(f"Teacher row missing depth key {depth!r}")
    entry = teacher_row[depth]
    ids_raw = entry["top64_ids"]
    lps_raw = entry["top64_lps"]
    if len(ids_raw) == 0 or len(ids_raw) != len(lps_raw):
        raise ValueError(
            f"Invalid top64 arrays for {depth}: len(ids)={len(ids_raw)}, len(lps)={len(lps_raw)}"
        )
    idx = torch.tensor(ids_raw, device=device, dtype=torch.long)
    if int(idx.min().item()) < 0 or int(idx.max().item()) >= vocab_size:
        raise ValueError(f"Teacher token ID out of range [0, {vocab_size})")
    if int(torch.unique(idx).numel()) != int(idx.numel()):
        raise ValueError(f"Duplicate token IDs detected in {depth}.top64_ids")
    lps = torch.tensor(lps_raw, device=device, dtype=torch.float64)
    if not bool(torch.isfinite(lps).all().item()):
        raise ValueError(f"Non-finite log-probs in {depth}.top64_lps")
    return idx, lps


def _check_1d_logits(logits: torch.Tensor) -> torch.Tensor:
    if logits.ndim != 1:
        raise ValueError(f"Expected 1D [vocab] logits, got shape {tuple(logits.shape)}")
    if not bool(torch.isfinite(logits).all().item()):
        raise ValueError("Student logits contain NaN or Inf")
    return logits


def topk_renorm_kl(
    logits: torch.Tensor,
    teacher_row: Mapping[str, Any],
    depth: str,
    beta: float = 1.0,
) -> torch.Tensor:
    """Truncated top-K renormalized KL: sum_{i in K} p_i (log p_i - log q_i).

    Matches the exact historical `c32_kl` formula in `g3_train.py` when depth='R3'
    and beta=1.0.
    """
    logits = _check_1d_logits(logits)
    beta_f = float(beta)
    if not math.isfinite(beta_f) or beta_f <= 0.0:
        raise ValueError(f"beta must be finite and > 0, got {beta}")

    idx, lps_f64 = _extract_topk(teacher_row, depth, logits.shape[0], logits.device)
    logits_f = logits.float()
    log_q = F.log_softmax(logits_f, dim=-1)
    scaled_lps = (lps_f64 * beta_f).to(dtype=torch.float32)
    log_p = F.log_softmax(scaled_lps, dim=-1)
    p = log_p.exp()
    return (p * (log_p - log_q[idx])).sum()


def topk_tail_kl(
    logits: torch.Tensor,
    teacher_row: Mapping[str, Any],
    depth: str,
) -> torch.Tensor:
    """Proper (K+1)-bucket full-mass KL divergence: KL([p_K, p_tail] || [q_K, q_tail]).

    Uses logsumexp over the complement indices K^c for `log q_tail` and FP64 on
    the teacher mass balance `1 - sum_{i in K} exp(lp_i)` so that the loss is
    finite and non-negative even as `top64_mass -> 1 - 1e-9`.
    """
    logits = _check_1d_logits(logits)
    vocab_size = logits.shape[0]
    idx, lps_f64 = _extract_topk(teacher_row, depth, vocab_size, logits.device)
    if idx.numel() >= vocab_size:
        raise ValueError(f"top-K size ({idx.numel()}) must be < vocab_size ({vocab_size})")

    # Compute student log-probabilities in FP64 to preserve exact simplex balance
    # and prevent cancellation when top-K mass approaches 1.0.
    logits_f64 = logits.to(dtype=torch.float64)
    logits_in = logits_f64.index_select(0, idx)
    lse_in = torch.logsumexp(logits_in, dim=0)

    comp_mask = torch.ones(vocab_size, device=logits.device, dtype=torch.bool)
    comp_mask[idx] = False
    logits_out = logits_f64.masked_select(comp_mask)
    lse_out = torch.logsumexp(logits_out, dim=0)

    lse_all = torch.logaddexp(lse_in, lse_out)
    log_q_in = logits_in - lse_all
    log_q_tail = lse_out - lse_all

    # Teacher unrenormalized probabilities from full-vocab log_softmax entries.
    # Handle tiny FP32 serialization overshoot (> 1.0) without turning p_tail negative.
    p_in = torch.exp(lps_f64)
    p_sum = p_in.sum()
    if float(p_sum.item()) >= 1.0:
        p_in = p_in / p_sum
        p_tail = torch.zeros((), device=logits.device, dtype=torch.float64)
        kl_in = (p_in * (torch.log(p_in.clamp_min(1e-300)) - log_q_in)).sum()
        kl = kl_in
    else:
        p_tail = 1.0 - p_sum
        kl_in = (p_in * (lps_f64 - log_q_in)).sum()
        kl_tail = p_tail * (torch.log(p_tail) - log_q_tail)
        kl = kl_in + kl_tail

    out_dtype = logits.dtype if logits.dtype in (torch.float32, torch.float64) else torch.float32
    return kl.to(dtype=out_dtype)


def c32_kl_loss(logits: torch.Tensor, teacher_row: Mapping[str, Any]) -> torch.Tensor:
    return topk_renorm_kl(logits, teacher_row, depth="R3", beta=1.0)


def c22_kl_loss(logits: torch.Tensor, teacher_row: Mapping[str, Any]) -> torch.Tensor:
    return topk_renorm_kl(logits, teacher_row, depth="R2", beta=1.0)


def c32_kl_tail_loss(logits: torch.Tensor, teacher_row: Mapping[str, Any]) -> torch.Tensor:
    return topk_tail_kl(logits, teacher_row, depth="R3")


def c22_kl_tail_loss(logits: torch.Tensor, teacher_row: Mapping[str, Any]) -> torch.Tensor:
    return topk_tail_kl(logits, teacher_row, depth="R2")


def conditional_topk_entropy(lps: torch.Tensor, beta: float = 1.0) -> torch.Tensor:
    """Shannon entropy H(softmax(beta * lps)) in nats (FP64)."""
    scaled = lps.to(dtype=torch.float64) * float(beta)
    log_p = F.log_softmax(scaled, dim=-1)
    p = log_p.exp()
    return -(p * log_p).sum(dim=-1)


@dataclass
class TempMatchFit:
    beta: float
    r2_mean_entropy_raw: float
    r2_mean_entropy_matched: float
    r3_mean_entropy: float
    n_train: int
    clamped: bool
    entropy_abs_err: float


def fit_r2_temperature_to_r3_entropy(
    train_rows: Sequence[Mapping[str, Any]],
    beta_min: float = 1e-3,
    beta_max: float = 1e3,
    iters: int = 80,
) -> TempMatchFit:
    """Fit scalar inverse temperature beta* on TRAIN rows ONLY.

    Finds beta* > 0 so that mean H(softmax(beta* * R2.top64_lps)) equals
    mean H(softmax(R3.top64_lps)). Because H(beta) is strictly decreasing in
    beta (for non-uniform log-probs), bisection in log-beta is unique and exact.
    """
    if not train_rows:
        raise ValueError("train_rows must be non-empty")
    if beta_min <= 0.0 or beta_max <= beta_min:
        raise ValueError(f"Invalid beta bracket: [{beta_min}, {beta_max}]")

    r2_list = [torch.tensor(r["R2"]["top64_lps"], dtype=torch.float64) for r in train_rows]
    r3_list = [torch.tensor(r["R3"]["top64_lps"], dtype=torch.float64) for r in train_rows]

    def mean_h(tensors: list[torch.Tensor], beta: float) -> float:
        return sum(float(conditional_topk_entropy(t, beta=beta).item()) for t in tensors) / len(tensors)

    h_r3 = mean_h(r3_list, 1.0)
    h_r2_raw = mean_h(r2_list, 1.0)
    h_lo = mean_h(r2_list, beta_min)  # highest entropy
    h_hi = mean_h(r2_list, beta_max)  # lowest entropy

    clamped = False
    if h_r3 >= h_lo:
        beta_star = float(beta_min)
        h_matched = h_lo
        clamped = True
    elif h_r3 <= h_hi:
        beta_star = float(beta_max)
        h_matched = h_hi
        clamped = True
    else:
        lo_log = math.log(beta_min)
        hi_log = math.log(beta_max)
        for _ in range(iters):
            mid_log = 0.5 * (lo_log + hi_log)
            mid_b = math.exp(mid_log)
            h_mid = mean_h(r2_list, mid_b)
            if h_mid > h_r3:
                lo_log = mid_log  # need higher beta to reduce entropy
            else:
                hi_log = mid_log
        beta_star = math.exp(0.5 * (lo_log + hi_log))
        h_matched = mean_h(r2_list, beta_star)

    return TempMatchFit(
        beta=beta_star,
        r2_mean_entropy_raw=h_r2_raw,
        r2_mean_entropy_matched=h_matched,
        r3_mean_entropy=h_r3,
        n_train=len(train_rows),
        clamped=clamped,
        entropy_abs_err=abs(h_matched - h_r3),
    )


def r2_temp_matched_kl_loss(
    logits: torch.Tensor, teacher_row: Mapping[str, Any], beta: float
) -> torch.Tensor:
    return topk_renorm_kl(logits, teacher_row, depth="R2", beta=beta)


def compute_objective_loss(
    logits: torch.Tensor,
    teacher_row: Mapping[str, Any],
    objective: str,
    r2_beta: float | None = None,
) -> torch.Tensor:
    """Unified dispatcher for the 5 soft-distillation objectives."""
    if objective == "c32_kl":
        return c32_kl_loss(logits, teacher_row)
    if objective == "c22_kl":
        return c22_kl_loss(logits, teacher_row)
    if objective == "c32_kl_tail":
        return c32_kl_tail_loss(logits, teacher_row)
    if objective == "c22_kl_tail":
        return c22_kl_tail_loss(logits, teacher_row)
    if objective == "r2_temp_matched_kl":
        if r2_beta is None:
            raise ValueError("r2_beta (fitted on train only) is required for r2_temp_matched_kl")
        return r2_temp_matched_kl_loss(logits, teacher_row, beta=r2_beta)
    raise ValueError(f"Unknown objective {objective!r}; expected one of {SUPPORTED_OBJECTIVES}")


def equalized_cosine_lr(
    step_1idx: int,
    total_steps: int = 24,
    warmup_steps: int = 2,
    min_ratio: float = 0.2,
) -> float:
    """Cosine LR multiplier matching `g3_train.py` equal-clock schedule."""
    if step_1idx <= 0:
        raise ValueError(f"step_1idx must be >= 1, got {step_1idx}")
    if total_steps <= 0:
        raise ValueError(f"total_steps must be >= 1, got {total_steps}")
    if warmup_steps < 0:
        raise ValueError(f"warmup_steps must be >= 0, got {warmup_steps}")
    if not (0.0 <= min_ratio <= 1.0):
        raise ValueError(f"min_ratio must be in [0, 1], got {min_ratio}")

    if warmup_steps > 0 and step_1idx <= warmup_steps:
        return float(step_1idx) / float(warmup_steps)
    prog = float(step_1idx - warmup_steps) / float(max(1, total_steps - warmup_steps))
    prog = min(1.0, max(0.0, prog))
    return float(min_ratio + 0.5 * (1.0 - min_ratio) * (1.0 + math.cos(math.pi * prog)))


def set_optimizer_lr(
    opt: torch.optim.Optimizer,
    step_1idx: int,
    total_steps: int = 24,
    warmup_steps: int = 2,
    min_ratio: float = 0.2,
) -> float:
    """Apply equalized cosine multiplier to every param group's `base_lr`."""
    mult = equalized_cosine_lr(
        step_1idx=step_1idx,
        total_steps=total_steps,
        warmup_steps=warmup_steps,
        min_ratio=min_ratio,
    )
    for g in opt.param_groups:
        if "base_lr" not in g:
            raise KeyError("Optimizer param_group missing 'base_lr'")
        g["lr"] = float(g["base_lr"]) * mult
    return mult


@dataclass
class CheckpointRecord:
    step: int
    metric: float
    extra: dict[str, Any]


class CheckpointTracker:
    """Tracks label-free fixed-step checkpoint separately from dev-selected best."""

    def __init__(
        self,
        fixed_step: int = 24,
        metric_name: str = "mean_nll",
        higher_is_better: bool = False,
    ):
        self.fixed_step = int(fixed_step)
        self.metric_name = metric_name
        self.higher_is_better = bool(higher_is_better)
        self.history: list[CheckpointRecord] = []
        self.fixed: CheckpointRecord | None = None
        self.best_dev: CheckpointRecord | None = None

    def update(self, step_1idx: int, metric_value: float, **extra: Any) -> tuple[bool, bool]:
        """Record an evaluation snapshot; returns (is_new_best_dev, is_fixed_step)."""
        step = int(step_1idx)
        val = float(metric_value)
        if not math.isfinite(val):
            raise ValueError(f"Non-finite dev metric at step {step}: {val}")
        rec = CheckpointRecord(step=step, metric=val, extra=dict(extra))
        self.history.append(rec)

        is_best = False
        if self.best_dev is None or (
            val > self.best_dev.metric if self.higher_is_better else val < self.best_dev.metric
        ):
            self.best_dev = rec
            is_best = True

        is_fixed = step == self.fixed_step
        if is_fixed:
            self.fixed = rec
        return is_best, is_fixed

    def summary(self) -> dict[str, Any]:
        return dict(
            metric_name=self.metric_name,
            higher_is_better=self.higher_is_better,
            fixed_step=self.fixed_step,
            fixed=(
                dict(step=self.fixed.step, metric=self.fixed.metric, extra=self.fixed.extra)
                if self.fixed is not None
                else None
            ),
            best_dev=(
                dict(
                    step=self.best_dev.step,
                    metric=self.best_dev.metric,
                    extra=self.best_dev.extra,
                )
                if self.best_dev is not None
                else None
            ),
            n_evals=len(self.history),
        )

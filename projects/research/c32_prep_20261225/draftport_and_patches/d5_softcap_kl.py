#!/usr/bin/env python3
"""Dual softcap/raw full-vocab KL verification utility for D5 loop quantization.

Fixes `d5_loopquant.py:341-345`, which evaluated `model.lm_head(h)` without
applying `model.logit_softcap` (tanh softcapping with cap=30.0). Computes exact
full-vocab KL(p_ref || p_quant), top-1 flip rate, and NLL delta under both
`softcap=30.0` and `softcap=None` in a single forward pass so historical raw-logit
D5 results can be reconciled apples-to-apples with true model-output logits.
"""

from __future__ import annotations

import statistics
from typing import Any, Callable, Sequence

import torch
import torch.nn.functional as F


DEFAULT_SOFTCAP = 30.0


def apply_logit_softcap(logits: torch.Tensor, softcap: float | None) -> torch.Tensor:
    """Apply Gemma/Inkling tanh logit softcapping when softcap is positive."""
    x = logits.float()
    if softcap is None:
        return x
    cap = float(softcap)
    if cap <= 0.0:
        raise ValueError(f"softcap must be positive or None, got {softcap}")
    return cap * torch.tanh(x / cap)


def compare_logits_pair(
    logits_ref_raw: torch.Tensor,
    logits_quant_raw: torch.Tensor,
    target_ids: torch.Tensor | None = None,
    softcap: float | None = DEFAULT_SOFTCAP,
) -> dict[str, Any]:
    """Compare raw logits `[T, V]` (or `[V]`) under the specified softcap setting.

    Returns token-level arrays (`kl_tok`, `flips`, optional `nll_ref`, `nll_q`) and
    aggregate summary scalars.
    """
    if logits_ref_raw.shape != logits_quant_raw.shape:
        raise ValueError(
            f"Logits shape mismatch: ref={tuple(logits_ref_raw.shape)} "
            f"vs quant={tuple(logits_quant_raw.shape)}"
        )
    if logits_ref_raw.ndim == 1:
        lr_in = logits_ref_raw.unsqueeze(0)
        lq_in = logits_quant_raw.unsqueeze(0)
        tgt_in = target_ids.unsqueeze(0) if target_ids is not None and target_ids.ndim == 0 else target_ids
    elif logits_ref_raw.ndim == 2:
        lr_in = logits_ref_raw
        lq_in = logits_quant_raw
        tgt_in = target_ids
    else:
        raise ValueError(f"Expected 1D or 2D logits, got shape {tuple(logits_ref_raw.shape)}")

    if not bool(torch.isfinite(lr_in).all().item()) or not bool(torch.isfinite(lq_in).all().item()):
        raise ValueError("Input logits contain NaN or Inf")

    lr = apply_logit_softcap(lr_in, softcap)
    lq = apply_logit_softcap(lq_in, softcap)

    log_p_ref = F.log_softmax(lr, dim=-1)
    p_ref = log_p_ref.exp()
    log_p_q = F.log_softmax(lq, dim=-1)

    kl_tok = (p_ref * (log_p_ref - log_p_q)).sum(dim=-1).clamp_min(0.0)
    flips = lr.argmax(dim=-1) != lq.argmax(dim=-1)

    out: dict[str, Any] = dict(
        softcap=None if softcap is None else float(softcap),
        n_pos=int(kl_tok.numel()),
        mean_kl=float(kl_tok.mean().item()),
        max_kl=float(kl_tok.max().item()),
        flip_rate=float(flips.float().mean().item()),
        n_flips=int(flips.sum().item()),
        kl_tok=kl_tok.detach().cpu(),
        flips=flips.detach().cpu(),
    )
    if tgt_in is not None:
        if tgt_in.ndim != 1 or tgt_in.shape[0] != lr.shape[0]:
            raise ValueError(
                f"target_ids shape {tuple(tgt_in.shape)} does not match T={lr.shape[0]}"
            )
        tgt_long = tgt_in.to(device=lr.device, dtype=torch.long)
        nll_ref = -log_p_ref.gather(-1, tgt_long.unsqueeze(-1)).squeeze(-1)
        nll_q = -log_p_q.gather(-1, tgt_long.unsqueeze(-1)).squeeze(-1)
        mean_ref = float(nll_ref.mean().item())
        mean_q = float(nll_q.mean().item())
        out["mean_nll_ref"] = mean_ref
        out["mean_nll_q"] = mean_q
        out["nll_delta"] = mean_q - mean_ref
        out["nll_ref"] = nll_ref.detach().cpu()
        out["nll_q"] = nll_q.detach().cpu()
    return out


def _aggregate_mode(per_seq: list[dict[str, Any]], all_kl: list[float], all_flips: int, all_pos: int, softcap: float | None) -> dict[str, Any]:
    all_kl_sorted = sorted(all_kl)
    n = len(all_kl_sorted)
    mean_nll_ref = sum(d["sum_nll_ref"] for d in per_seq) / all_pos
    mean_nll_q = sum(d["sum_nll_q"] for d in per_seq) / all_pos
    return dict(
        softcap=None if softcap is None else float(softcap),
        n_seqs=len(per_seq),
        n_pos=all_pos,
        mean_kl=sum(all_kl_sorted) / n,
        p95_kl=all_kl_sorted[min(n - 1, int(0.95 * n))],
        p99_kl=all_kl_sorted[min(n - 1, int(0.99 * n))],
        max_kl=all_kl_sorted[-1],
        flip_rate=all_flips / all_pos,
        n_flips=all_flips,
        mean_nll_ref=mean_nll_ref,
        mean_nll_q=mean_nll_q,
        nll_delta=mean_nll_q - mean_nll_ref,
        per_seq=per_seq,
    )


def evaluate_dual_softcap_logits(
    logits_ref_raw: torch.Tensor,
    logits_quant_raw: torch.Tensor,
    target_ids: torch.Tensor | None = None,
    softcap: float = DEFAULT_SOFTCAP,
) -> dict[str, Any]:
    """Single-call comparison returning both `softcapped` and `raw` D5 metrics."""
    capped = compare_logits_pair(logits_ref_raw, logits_quant_raw, target_ids=target_ids, softcap=softcap)
    raw = compare_logits_pair(logits_ref_raw, logits_quant_raw, target_ids=target_ids, softcap=None)
    raw_kl = raw["mean_kl"]
    reconcile = dict(
        kl_ratio_softcap_over_raw=(capped["mean_kl"] / raw_kl) if raw_kl > 1e-30 else None,
        kl_diff_softcap_minus_raw=capped["mean_kl"] - raw_kl,
        flip_rate_diff=capped["flip_rate"] - raw["flip_rate"],
    )
    if target_ids is not None:
        reconcile["nll_delta_diff"] = capped["nll_delta"] - raw["nll_delta"]
    return dict(softcapped=capped, raw=raw, reconciliation=reconcile)


def _default_score_span(seq_len: int, max_score: int) -> tuple[int, int]:
    en = seq_len - 1
    st = max(0, en - max_score)
    return st, en


def _default_pad_batch(chunk: Sequence[Sequence[int]], device: torch.device) -> tuple[torch.Tensor, torch.Tensor]:
    max_len = max(len(s) for s in chunk)
    x = torch.zeros((len(chunk), max_len), device=device, dtype=torch.long)
    am = torch.zeros((len(chunk), max_len), device=device, dtype=torch.long)
    for b, s in enumerate(chunk):
        x[b, : len(s)] = torch.tensor(s, device=device, dtype=torch.long)
        am[b, : len(s)] = 1
    return x, am


def compute_eval_metrics_dual(
    model: Any,
    ctrl: Any,
    seqs: Sequence[dict[str, Any]],
    refs: Sequence[Sequence[torch.Tensor]],
    bs: int,
    max_score: int = 64,
    softcap: float = DEFAULT_SOFTCAP,
    score_span_fn: Callable[[int, int], tuple[int, int]] | None = None,
    pad_batch_fn: Callable[[list[list[int]]], tuple[torch.Tensor, torch.Tensor]] | None = None,
) -> dict[str, Any]:
    """Drop-in replacement for `d5_loopquant.py:compute_eval_metrics` with dual softcap/raw KL.

    Runs `model.model(...)` and `model.lm_head(...)` exactly once per batch, then
    scores both `softcap=30.0` (true model output) and `softcap=None` (raw logits).
    """
    if softcap <= 0.0:
        raise ValueError(f"softcap must be positive, got {softcap}")
    span_fn = score_span_fn or _default_score_span
    device = next(model.parameters()).device

    modes: dict[str, tuple[float | None, list[dict[str, Any]], list[float], int, int]] = {
        "softcapped": (float(softcap), [], [], 0, 0),
        "raw": (None, [], [], 0, 0),
    }

    si_global = 0
    with torch.no_grad():
        for bi, i in enumerate(range(0, len(seqs), bs)):
            chunk = [d["ids"] for d in seqs[i : i + bs]]
            srcs = [d["src"] for d in seqs[i : i + bs]]
            if pad_batch_fn is not None:
                x, am = pad_batch_fn(chunk)
            else:
                x, am = _default_pad_batch(chunk, device=device)
            if ctrl is not None:
                ctrl.reset_counters(am)
            h_q = model.model(input_ids=x, attention_mask=am, use_cache=False).last_hidden_state

            for b, s in enumerate(chunk):
                st, en = span_fn(len(s), max_score)
                ref_h = refs[bi][b].to(device)
                q_h = h_q[b, st:en]
                tgt = torch.tensor(s[st + 1 : en + 1], device=device, dtype=torch.long)

                # Compute raw lm_head projections ONCE per sequence.
                logits_ref_raw = model.lm_head(ref_h).float()
                logits_q_raw = model.lm_head(q_h).float()

                for name, (cap_val, per_seq, all_kl, all_flips, all_pos) in list(modes.items()):
                    res = compare_logits_pair(
                        logits_ref_raw, logits_q_raw, target_ids=tgt, softcap=cap_val
                    )
                    kl_list = res["kl_tok"].tolist()
                    n_pos = res["n_pos"]
                    n_flips = res["n_flips"]
                    all_kl.extend(kl_list)
                    kl_sorted = sorted(kl_list)
                    p99_i = min(n_pos - 1, int(0.99 * n_pos))
                    per_seq.append(dict(
                        seq_idx=si_global,
                        src=srcs[b],
                        n_pos=n_pos,
                        sum_kl=sum(kl_list),
                        mean_kl=statistics.mean(kl_list),
                        p99_kl=kl_sorted[p99_i],
                        max_kl=max(kl_list),
                        n_flips=n_flips,
                        sum_nll_ref=float(res["nll_ref"].sum().item()),
                        sum_nll_q=float(res["nll_q"].sum().item()),
                    ))
                    modes[name] = (cap_val, per_seq, all_kl, all_flips + n_flips, all_pos + n_pos)
                si_global += 1

    agg_soft = _aggregate_mode(*modes["softcapped"][1:], softcap=float(softcap))
    agg_raw = _aggregate_mode(*modes["raw"][1:], softcap=None)
    raw_kl = agg_raw["mean_kl"]
    reconcile = dict(
        kl_ratio_softcap_over_raw=(agg_soft["mean_kl"] / raw_kl) if raw_kl > 1e-30 else None,
        kl_diff_softcap_minus_raw=agg_soft["mean_kl"] - raw_kl,
        flip_rate_diff=agg_soft["flip_rate"] - agg_raw["flip_rate"],
        nll_delta_diff=agg_soft["nll_delta"] - agg_raw["nll_delta"],
    )
    return dict(softcapped=agg_soft, raw=agg_raw, reconciliation=reconcile)


def format_reconciliation_table(dual_result: dict[str, Any]) -> str:
    """Format a compact markdown table comparing raw vs softcapped D5 metrics."""
    s = dual_result["softcapped"]
    r = dual_result["raw"]
    cap_label = f"softcap={s['softcap']:g}"
    lines = [
        "| metric | raw (historical D5) | " + cap_label + " | delta (cap - raw) |",
        "|---|---:|---:|---:|",
        f"| mean_kl | {r['mean_kl']:.6g} | {s['mean_kl']:.6g} | {s['mean_kl'] - r['mean_kl']:+.6g} |",
        f"| max_kl | {r['max_kl']:.6g} | {s['max_kl']:.6g} | {s['max_kl'] - r['max_kl']:+.6g} |",
        f"| flip_rate | {r['flip_rate']:.6g} | {s['flip_rate']:.6g} | {s['flip_rate'] - r['flip_rate']:+.6g} |",
    ]
    if "nll_delta" in s and "nll_delta" in r:
        lines.append(
            f"| nll_delta | {r['nll_delta']:+.6g} | {s['nll_delta']:+.6g} | {s['nll_delta'] - r['nll_delta']:+.6g} |"
        )
    if "p99_kl" in s and "p99_kl" in r:
        lines.append(
            f"| p99_kl | {r['p99_kl']:.6g} | {s['p99_kl']:.6g} | {s['p99_kl'] - r['p99_kl']:+.6g} |"
        )
    return "\n".join(lines)

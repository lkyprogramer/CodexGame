#!/usr/bin/env python3
"""CPU unit tests for DraftPort ridge solver, C22/C32 KL objectives, and D5 softcap KL."""

from __future__ import annotations

import json
import math
import os
import pathlib
import struct
import subprocess
import sys
import tempfile
import unittest

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

HERE = pathlib.Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import draftport_ridge as dp
import c32_loss_and_clock_objectives as obj
import d5_softcap_kl as d5


def _write_synthetic_safetensors(
    path: pathlib.Path,
    tensors_bf16: dict[str, np.ndarray],
    metadata: dict[str, str] | None = None,
) -> dict[str, bytes]:
    """Write a minimal valid BF16 safetensors file and return raw payload map."""
    header: dict = {}
    if metadata is not None:
        header["__metadata__"] = metadata
    raw_map: dict[str, bytes] = {}
    cursor = 0
    for name in sorted(tensors_bf16.keys()):
        arr = np.ascontiguousarray(tensors_bf16[name], dtype=np.float32)
        raw = np.ascontiguousarray(dp.f32_to_bf16_u16(arr), dtype="<u2").tobytes()
        raw_map[name] = raw
        header[name] = {
            "dtype": "BF16",
            "shape": list(arr.shape),
            "data_offsets": [cursor, cursor + len(raw)],
        }
        cursor += len(raw)
    hdr_bytes = json.dumps(header, separators=(",", ":")).encode("utf-8")
    pad = (8 - (len(hdr_bytes) % 8)) % 8
    hdr_bytes += b" " * pad
    with path.open("wb") as f:
        f.write(struct.pack("<Q", len(hdr_bytes)))
        f.write(hdr_bytes)
        for name in sorted(tensors_bf16.keys()):
            f.write(raw_map[name])
    return raw_map


def _make_teacher_row(
    case_id: str,
    logits_r2: torch.Tensor,
    logits_r3: torch.Tensor,
    k: int = 64,
) -> dict:
    def pack(lg: torch.Tensor) -> dict:
        lps = F.log_softmax(lg.double(), dim=-1)
        vals, ids = torch.topk(lps, k=k, dim=-1)
        return dict(
            top1_id=int(ids[0].item()),
            top2_id=int(ids[1].item()),
            margin=float((vals[0] - vals[1]).item()),
            gt_nll=float((-lps[int(ids[0].item())]).item()),
            gt_correct=True,
            top64_ids=[int(v) for v in ids.tolist()],
            top64_lps=[float(v) for v in vals.tolist()],
            top64_mass=float(vals.exp().sum().item()),
        )

    return dict(
        case_id=case_id,
        group_id=case_id,
        family="synthetic",
        gt_id=0,
        prefix_len=8,
        R2=pack(logits_r2),
        R3=pack(logits_r3),
    )


class TestDraftPortRidge(unittest.TestCase):
    def setUp(self) -> None:
        self.rng = np.random.default_rng(20261225)

    def test_streaming_merge_and_npz_exact_match(self) -> None:
        n, d_in, d_out = 180, 32, 12
        x = self.rng.normal(size=(n, d_in))
        w_true = self.rng.normal(scale=0.3, size=(d_out, d_in))
        b_true = self.rng.normal(scale=0.5, size=(d_out,))
        z = x @ w_true.T + b_true + 0.05 * self.rng.normal(size=(n, d_out))
        ids = np.arange(1000, 1000 + n, dtype=np.int64)
        w0 = self.rng.normal(scale=0.2, size=(d_out, d_in))

        single = dp.StreamingRidgeStats(d_in=d_in, d_out=d_out)
        single.update_paired_batch(x, z, ids, ids)

        shard_a = dp.StreamingRidgeStats(d_in=d_in, d_out=d_out)
        shard_b = dp.StreamingRidgeStats(d_in=d_in, d_out=d_out)
        shard_c = dp.StreamingRidgeStats(d_in=d_in, d_out=d_out)
        shard_a.update_paired_batch(x[:53], z[:53], ids[:53], ids[:53])
        shard_b.update_paired_batch(x[53:121], z[53:121], ids[53:121], ids[53:121])
        shard_c.update_paired_batch(
            torch.from_numpy(x[121:]),
            torch.from_numpy(z[121:]),
            torch.from_numpy(ids[121:]),
            torch.from_numpy(ids[121:]),
        )

        with tempfile.TemporaryDirectory() as td:
            pa = pathlib.Path(td) / "a.npz"
            pb = pathlib.Path(td) / "b.npz"
            shard_a.save_npz(pa)
            shard_b.save_npz(pb)
            merged = dp.StreamingRidgeStats.load_npz(pa).merge(
                dp.StreamingRidgeStats.load_npz(pb)
            ).merge(shard_c)

        for lam in (1e-4, 0.25, 5.0):
            s1 = dp.solve_b0_ridge(single, lam)
            s2 = dp.solve_b0_ridge(merged, lam)
            self.assertLess(np.max(np.abs(s1.weight - s2.weight)), 1e-10)
            self.assertAlmostEqual(s1.lam_eff, n * lam, places=12)

            a1 = dp.solve_b0_anchored(single, w0, lam)
            a2 = dp.solve_b0_anchored(merged, w0, lam)
            self.assertLess(np.max(np.abs(a1.weight - a2.weight)), 1e-10)

            b1 = dp.solve_b1_affine(single, lam)
            b2 = dp.solve_b1_affine(merged, lam)
            self.assertLess(np.max(np.abs(b1.weight - b2.weight)), 1e-10)
            self.assertLess(np.max(np.abs(b1.bias - b2.bias)), 1e-10)

            # Train MSE from sufficient stats must match direct matrix SSE/N*H.
            tr_m = merged.train_metrics(b2.weight, b2.bias)
            pred = x @ b2.weight.T + b2.bias
            mse_ref = float(np.mean((pred - z) ** 2))
            self.assertLess(abs(tr_m["train_pre_norm_mse"] - mse_ref), 1e-10)

    def test_anchored_limits_and_rank_deficiency(self) -> None:
        # Full-rank recovery and large-lambda anchoring.
        n, d_in, d_out = 200, 24, 10
        x = self.rng.normal(size=(n, d_in))
        w_true = self.rng.normal(scale=0.4, size=(d_out, d_in))
        w0 = self.rng.normal(scale=0.4, size=(d_out, d_in))
        z = x @ w_true.T
        ids = np.arange(n, dtype=np.int64)
        st = dp.StreamingRidgeStats(d_in=d_in, d_out=d_out)
        st.update_paired_batch(x, z, ids, ids)

        sol_small = dp.solve_b0_anchored(st, w0, lam=1e-10)
        self.assertLess(np.max(np.abs(sol_small.weight - w_true)), 1e-7)

        sol_large = dp.solve_b0_anchored(st, w0, lam=1e8)
        self.assertLess(np.max(np.abs(sol_large.weight - w0)), 1e-6)

        # Rank-deficient N < D: must not crash and must preserve W0 in null space.
        n_small, d_big = 12, 40
        x_low = self.rng.normal(size=(n_small, d_big))
        w_star = self.rng.normal(scale=0.2, size=(d_out, d_big))
        w0_low = self.rng.normal(scale=0.2, size=(d_out, d_big))
        z_low = x_low @ w_star.T
        ids_low = np.arange(n_small, dtype=np.int64)
        st_low = dp.StreamingRidgeStats(d_in=d_big, d_out=d_out)
        st_low.update_paired_batch(x_low, z_low, ids_low, ids_low)

        sol_rd = dp.solve_b0_anchored(st_low, w0_low, lam=1e-4)
        self.assertTrue(np.all(np.isfinite(sol_rd.weight)))
        # Compute orthonormal basis of null(X_low) via SVD.
        _, _, vt = np.linalg.svd(x_low, full_matrices=True)
        null_basis = vt[n_small:, :].T  # [d_big, d_big - n_small]
        null_diff = (sol_rd.weight - w0_low) @ null_basis
        self.assertLess(np.max(np.abs(null_diff)), 1e-10)

    def test_affine_recovery_and_eval_rmsnorm(self) -> None:
        n, d_in, d_out = 160, 16, 8
        x = self.rng.normal(loc=2.0, scale=1.0, size=(n, d_in))
        w_true = self.rng.normal(scale=0.5, size=(d_out, d_in))
        b_true = self.rng.normal(loc=-1.5, scale=0.7, size=(d_out,))
        z = x @ w_true.T + b_true
        ids = np.arange(n, dtype=np.int64)
        st = dp.StreamingRidgeStats(d_in=d_in, d_out=d_out)
        st.update_paired_batch(x, z, ids, ids)

        sol = dp.solve_b1_affine(st, lam=1e-10)
        self.assertLess(np.max(np.abs(sol.weight - w_true)), 1e-7)
        self.assertLess(np.max(np.abs(sol.bias - b_true)), 1e-7)

        rw = np.linspace(0.5, 1.5, d_out)
        ev = dp.evaluate_projection(sol.weight, sol.bias, x[:20], z[:20], rms_weight=rw)
        self.assertLess(ev["pre_norm_mse"], 1e-14)
        self.assertGreater(ev["pre_norm_r2"], 0.999999999)
        self.assertGreater(ev["pre_norm_cos"], 0.999999999)
        self.assertGreater(ev["post_rmsnorm_cos"], 0.999999999)

    def test_fail_closed_guards(self) -> None:
        st = dp.StreamingRidgeStats(d_in=6, d_out=4)
        x = np.ones((5, 6), dtype=np.float64)
        z = np.ones((5, 4), dtype=np.float64)
        ids = np.array([1, 2, 3, 4, 5], dtype=np.int64)

        bad_ids = np.array([1, 2, 99, 4, 5], dtype=np.int64)
        with self.assertRaises(ValueError):
            st.update_paired_batch(x, z, ids, bad_ids)

        with self.assertRaises(ValueError):
            st.update_paired_batch(x, z, ids[:4], ids[:4])

        with self.assertRaises(ValueError):
            st.update_paired_batch(x, z, ids.astype(np.float32), ids.astype(np.float32))

        x_nan = x.copy()
        x_nan[2, 1] = np.nan
        with self.assertRaises(ValueError):
            st.update_paired_batch(x_nan, z, ids, ids)

        z_inf = z.copy()
        z_inf[0, 0] = np.inf
        with self.assertRaises(ValueError):
            st.update_paired_batch(x, z_inf, ids, ids)

        self.assertEqual(st.n, 0)

    def test_export_81_key_safetensors_preserves_80_bytes(self) -> None:
        tensors: dict[str, np.ndarray] = {}
        for i in range(80):
            tensors[f"layers.{i}.weight"] = self.rng.normal(scale=0.5, size=(4, 6)).astype(
                np.float32
            )
        tensors["fc.weight"] = self.rng.normal(scale=0.2, size=(8, 16)).astype(np.float32)
        new_fc = self.rng.normal(scale=0.35, size=(8, 16)).astype(np.float32)

        with tempfile.TemporaryDirectory() as td:
            src = pathlib.Path(td) / "src.safetensors"
            dst = pathlib.Path(td) / "dst.safetensors"
            rcp = pathlib.Path(td) / "receipt.json"
            orig_raw = _write_synthetic_safetensors(src, tensors, metadata={"format": "pt"})

            # Default expected_shape=(2304, 9216) must fail closed on wrong shape.
            with self.assertRaises(ValueError):
                dp.export_patched_dflash2_safetensors(src, dst, new_fc, expected_total_keys=81)

            receipt = dp.export_patched_dflash2_safetensors(
                src,
                dst,
                new_fc,
                fc_key="fc.weight",
                expected_shape=(8, 16),
                expected_total_keys=81,
                receipt_path=rcp,
            )
            self.assertEqual(receipt["total_tensor_keys"], 81)
            self.assertEqual(receipt["untouched_keys_verified"], 80)
            self.assertTrue(rcp.exists())
            rcp_data = json.loads(rcp.read_text(encoding="utf-8"))
            self.assertFalse(
                any(isinstance(v, str) and v.startswith("/") for v in rcp_data.values())
            )

            # Verify raw bytes of all 80 untouched tensors and BF16 payload of fc.weight.
            hdr, start = dp.read_safetensors_header(dst)
            self.assertEqual(hdr["__metadata__"], {"format": "pt"})
            with dst.open("rb") as f:
                for k, orig_bytes in orig_raw.items():
                    s0, s1 = hdr[k]["data_offsets"]
                    f.seek(start + s0)
                    got = f.read(s1 - s0)
                    if k == "fc.weight":
                        exp = np.ascontiguousarray(dp.f32_to_bf16_u16(new_fc), dtype="<u2").tobytes()
                        self.assertEqual(got, exp)
                    else:
                        self.assertEqual(got, orig_bytes)

            read_back, _ = dp.read_safetensors_tensor_f32(dst, "fc.weight")
            self.assertTrue(np.allclose(read_back, new_fc, rtol=1e-2, atol=1e-2))

    def test_lambda_grid_and_cli_smoke(self) -> None:
        n, d_in, d_out = 90, 12, 6
        x = self.rng.normal(size=(n, d_in))
        w_true = self.rng.normal(scale=0.3, size=(d_out, d_in))
        z = x @ w_true.T + 0.1 * self.rng.normal(size=(n, d_out))
        ids = np.arange(n, dtype=np.int64)
        st = dp.StreamingRidgeStats(d_in=d_in, d_out=d_out)
        st.update_paired_batch(x[:60], z[:60], ids[:60], ids[:60])

        with tempfile.TemporaryDirectory() as td:
            sp = pathlib.Path(td) / "stats.npz"
            dv = pathlib.Path(td) / "dev.npz"
            oj = pathlib.Path(td) / "grid.json"
            ow = pathlib.Path(td) / "best_w.npy"
            st.save_npz(sp)
            np.savez(dv, X_dev=x[60:], Z_dev=z[60:])
            proc = subprocess.run(
                [
                    sys.executable,
                    str(HERE / "draftport_ridge.py"),
                    "eval-grid",
                    "--stats",
                    str(sp),
                    "--dev-npz",
                    str(dv),
                    "--solvers",
                    "b0_ridge,b1_affine",
                    "--lambdas",
                    "1e-3,1e-1,1.0",
                    "--out-json",
                    str(oj),
                    "--out-weight-npy",
                    str(ow),
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertEqual(proc.returncode, 0)
            payload = json.loads(oj.read_text(encoding="utf-8"))
            self.assertEqual(len(payload["records"]), 6)
            self.assertEqual(np.load(ow).shape, (d_out, d_in))


class TestC32LossAndClockObjectives(unittest.TestCase):
    def setUp(self) -> None:
        torch.manual_seed(42)

    def test_tail_kl_exact_zero_nonneg_and_mass_sensitive(self) -> None:
        vocab = 256
        logits_r2 = torch.randn(vocab, dtype=torch.float64) * 1.5
        logits_r3 = torch.randn(vocab, dtype=torch.float64) * 2.0
        row = _make_teacher_row("c0", logits_r2, logits_r3, k=64)

        # Exact match -> 0.0 for both c22_kl_tail and c32_kl_tail.
        kl2 = obj.c22_kl_tail_loss(F.log_softmax(logits_r2, dim=-1), row)
        kl3 = obj.c32_kl_tail_loss(F.log_softmax(logits_r3, dim=-1), row)
        self.assertLess(abs(float(kl2.item())), 1e-12)
        self.assertLess(abs(float(kl3.item())), 1e-12)

        # Random student logits -> strictly non-negative.
        for _ in range(10):
            s = torch.randn(vocab, dtype=torch.float32, requires_grad=True)
            l2 = obj.c22_kl_tail_loss(s, row)
            l3 = obj.c32_kl_tail_loss(s, row)
            self.assertGreaterEqual(float(l2.item()), -1e-7)
            self.assertGreaterEqual(float(l3.item()), -1e-7)
            l3.backward()
            self.assertTrue(bool(torch.isfinite(s.grad).all().item()))

        # Mass-inflation test: keep conditional ratios inside top-64 exact, boost top-64 mass.
        # Renormalized KL is unchanged (strictly decreases when mass inflates!), whereas
        # tail KL is strictly > 0 and penalizes the mass mismatch.
        idx3 = torch.tensor(row["R3"]["top64_ids"], dtype=torch.long)
        inflated = F.log_softmax(logits_r3, dim=-1).clone()
        inflated[idx3] += 4.0  # pushes almost all probability into top-64
        self.assertGreater(float(obj.c32_kl_tail_loss(inflated, row).item()), 1e-2)
        self.assertLess(
            float(obj.c32_kl_loss(inflated, row).item()),
            float(obj.c32_kl_loss(F.log_softmax(logits_r3, dim=-1), row).item()),
        )

    def test_tail_kl_near_unit_mass_finite(self) -> None:
        vocab = 128
        # Construct teacher with top64_mass = 1 - 1e-9.
        lps_r3 = torch.full((vocab,), -30.0, dtype=torch.float64)
        logits_in = torch.linspace(4.0, -1.0, 64, dtype=torch.float64)
        p_in = F.softmax(logits_in, dim=-1) * (1.0 - 1e-9)
        lps_r3[:64] = torch.log(p_in)
        p_tail_rem = 1e-9 / (vocab - 64)
        lps_r3[64:] = math.log(p_tail_rem)
        row = _make_teacher_row("peaky", lps_r3, lps_r3, k=64)

        student = lps_r3.clone().detach().requires_grad_(True)
        loss = obj.c32_kl_tail_loss(student, row)
        self.assertTrue(bool(torch.isfinite(loss).item()))
        self.assertGreaterEqual(float(loss.item()), -1e-7)
        self.assertLess(abs(float(loss.item())), 1e-8)
        loss.backward()
        self.assertTrue(bool(torch.isfinite(student.grad).all().item()))

        # Also test tiny float32 serialization overshoot (sum > 1.0).
        row_over = json.loads(json.dumps(row))
        row_over["R3"]["top64_lps"] = [v + 1e-7 for v in row_over["R3"]["top64_lps"]]
        loss_over = obj.c32_kl_tail_loss(student.detach().float(), row_over)
        self.assertTrue(bool(torch.isfinite(loss_over).item()))
        self.assertGreaterEqual(float(loss_over.item()), -1e-7)

    def test_c22_kl_matches_r2_and_temp_match_entropy(self) -> None:
        vocab = 256
        rows = []
        for i in range(16):
            base = torch.randn(vocab, dtype=torch.float64)
            # R3 is sharper (lower entropy) than R2.
            r2 = base * 1.1
            r3 = base * 2.2
            rows.append(_make_teacher_row(f"t{i}", r2, r3, k=64))

        fit = obj.fit_r2_temperature_to_r3_entropy(rows)
        self.assertFalse(fit.clamped)
        self.assertGreater(fit.beta, 1.5)
        self.assertLess(fit.entropy_abs_err, 1e-8)

        # Verify c22_kl reads R2 and matches exact manual formula.
        s = torch.randn(vocab, dtype=torch.float32)
        got = obj.compute_objective_loss(s, rows[0], "c22_kl")
        idx2 = torch.tensor(rows[0]["R2"]["top64_ids"], dtype=torch.long)
        l2 = torch.tensor(rows[0]["R2"]["top64_lps"], dtype=torch.float32)
        p2 = F.softmax(l2, dim=-1)
        log_q = F.log_softmax(s, dim=-1)
        ref = (p2 * (torch.log(p2.clamp_min(1e-12)) - log_q[idx2])).sum()
        self.assertLess(abs(float((got - ref).item())), 1e-6)

        got_tm = obj.compute_objective_loss(s, rows[0], "r2_temp_matched_kl", r2_beta=fit.beta)
        self.assertTrue(bool(torch.isfinite(got_tm).item()))

    def test_equalized_cosine_lr_and_checkpoint_tracker(self) -> None:
        mults = [obj.equalized_cosine_lr(s, total_steps=24, warmup_steps=2, min_ratio=0.2) for s in range(1, 25)]
        self.assertAlmostEqual(mults[0], 0.5, places=12)
        self.assertAlmostEqual(mults[1], 1.0, places=12)
        self.assertAlmostEqual(mults[-1], 0.2, places=12)
        # Monotonic decrease after warmup.
        for a, b in zip(mults[1:], mults[2:]):
            self.assertGreaterEqual(a, b)

        tracker = obj.CheckpointTracker(fixed_step=24, metric_name="mean_nll", higher_is_better=False)
        self.assertEqual(tracker.update(8, 2.5), (True, False))
        self.assertEqual(tracker.update(16, 2.1), (True, False))
        self.assertEqual(tracker.update(24, 2.3), (False, True))
        summ = tracker.summary()
        self.assertEqual(summ["best_dev"]["step"], 16)
        self.assertEqual(summ["fixed"]["step"], 24)

    def test_optional_real_teacher_schema(self) -> None:
        t_path = os.environ.get("G3_TEACHERS_PATH")
        if not t_path:
            self.skipTest("G3_TEACHERS_PATH not set; skipping optional real-teacher test")
        payload, by_id = obj.load_teacher_rows(t_path)
        self.assertGreater(len(by_id), 0)
        rows = payload["rows"]
        vocab = max(max(r["R2"]["top64_ids"] + r["R3"]["top64_ids"]) for r in rows) + 16
        logits = torch.randn(vocab, dtype=torch.float32)
        fit = obj.fit_r2_temperature_to_r3_entropy(rows)
        for name in obj.SUPPORTED_OBJECTIVES:
            loss = obj.compute_objective_loss(logits, rows[0], name, r2_beta=fit.beta)
            self.assertTrue(bool(torch.isfinite(loss).item()))
            if name.endswith("_tail"):
                self.assertGreaterEqual(float(loss.item()), -1e-7)


class TestD5SoftcapKL(unittest.TestCase):
    def test_identical_inputs_zero_kl(self) -> None:
        torch.manual_seed(0)
        lg = torch.randn(16, 1024) * 5.0
        tgt = torch.randint(0, 1024, (16,))
        res = d5.evaluate_dual_softcap_logits(lg, lg.clone(), target_ids=tgt, softcap=30.0)
        for mode in ("softcapped", "raw"):
            self.assertEqual(res[mode]["mean_kl"], 0.0)
            self.assertEqual(res[mode]["flip_rate"], 0.0)
            self.assertEqual(res[mode]["nll_delta"], 0.0)

    def test_extreme_outlier_bounded_under_softcap(self) -> None:
        v = 512
        ref = torch.zeros(4, v)
        qnt = torch.zeros(4, v)
        ref[:, 0] = 1e4
        qnt[:, 1] = 1e4
        res = d5.evaluate_dual_softcap_logits(ref, qnt, softcap=30.0)
        self.assertGreater(res["raw"]["mean_kl"], 1000.0)
        self.assertTrue(math.isfinite(res["softcapped"]["mean_kl"]))
        self.assertLess(res["softcapped"]["mean_kl"], 65.0)
        self.assertEqual(res["softcapped"]["flip_rate"], 1.0)
        self.assertEqual(res["raw"]["flip_rate"], 1.0)

    def test_compute_eval_metrics_dual_single_lm_head_pass(self) -> None:
        class DummyInner(nn.Module):
            def __init__(self, hidden: int):
                super().__init__()
                self.hidden = hidden
                self.p = nn.Parameter(torch.zeros(1))

            def forward(self, input_ids, attention_mask, use_cache=False):
                b, l = input_ids.shape
                h = torch.randn(b, l, self.hidden)
                return type("Out", (), {"last_hidden_state": h})()

        class DummyModel(nn.Module):
            def __init__(self, hidden: int = 8, vocab: int = 64):
                super().__init__()
                self.model = DummyInner(hidden)
                self.lm_head = nn.Linear(hidden, vocab, bias=False)
                self.lm_head_calls = 0
                orig = self.lm_head.forward

                def wrapped(x):
                    self.lm_head_calls += 1
                    return orig(x)

                self.lm_head.forward = wrapped

        torch.manual_seed(7)
        m = DummyModel()
        seqs = [
            {"ids": [1, 2, 3, 4, 5, 6], "src": "a"},
            {"ids": [7, 8, 9, 10, 11, 12], "src": "b"},
        ]
        refs = [[torch.randn(5, 8), torch.randn(5, 8)]]
        out = d5.compute_eval_metrics_dual(m, ctrl=None, seqs=seqs, refs=refs, bs=2, max_score=64, softcap=30.0)
        # Exactly 2 lm_head calls per sequence (1 ref + 1 quant), NOT duplicated for raw vs softcap.
        self.assertEqual(m.lm_head_calls, 4)
        self.assertEqual(out["softcapped"]["n_pos"], 10)
        self.assertEqual(out["raw"]["n_pos"], 10)
        table = d5.format_reconciliation_table(out)
        self.assertIn("softcap=30", table)
        self.assertIn("raw (historical D5)", table)


if __name__ == "__main__":
    unittest.main()

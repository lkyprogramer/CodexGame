#!/usr/bin/env python3
"""Unit and integration verification tests for C32 spectral & control delta tools.

Runs synthetic unit tests always, and verifies exported `.safetensors` artifacts
when `--weights-dir` (or env var `C32_WEIGHTS_DIR`) is provided.
"""

from __future__ import annotations

import json
import math
import os
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

TOOL_DIR = Path(__file__).resolve().parent
if str(TOOL_DIR) not in sys.path:
    sys.path.insert(0, str(TOOL_DIR))

import build_spectral_and_control_deltas as mod  # noqa: E402


def make_synthetic_c32(seed: int = 123) -> dict[str, np.ndarray]:
    rng = np.random.default_rng(seed)
    tensors: dict[str, np.ndarray] = {}
    for key, shape in mod.expected_schema().items():
        if key == mod.DELTA_QUERY_KEY:
            tensors[key] = (rng.standard_normal(shape) * 0.01).astype(np.float32)
        else:
            tensors[key] = (rng.standard_normal(shape) * 0.02).astype(np.float32)
    return tensors


class TestSafetensorsIO(unittest.TestCase):
    def test_header_alignment_and_roundtrip(self) -> None:
        tensors = {
            "b": np.arange(12, dtype=np.float32).reshape(3, 4),
            "a_odd_key_len": np.linspace(-1.0, 1.0, 7, dtype=np.float32),
        }
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "test.safetensors"
            digest, nbytes = mod.write_safetensors_f32(out, tensors, metadata={"note": "rt"}, write_sha256=True)
            raw = out.read_bytes()
            self.assertEqual(len(raw), nbytes)
            header_len = int.from_bytes(raw[:8], "little")
            self.assertEqual(header_len % 8, 0, "Header length must be 8-byte aligned")
            sha_file = Path(td) / "test.safetensors.sha256"
            self.assertTrue(sha_file.exists())
            self.assertEqual(sha_file.read_text().strip().split()[0], digest)

            loaded, meta, read_digest = mod.read_safetensors_f32(out)
            self.assertEqual(read_digest, digest)
            self.assertEqual(meta, {"note": "rt"})
            self.assertEqual(set(loaded.keys()), set(tensors.keys()))
            for k in tensors:
                self.assertEqual(loaded[k].dtype, np.float32)
                self.assertEqual(loaded[k].shape, tensors[k].shape)
                np.testing.assert_array_equal(loaded[k], tensors[k])


class TestSpectralAndControls(unittest.TestCase):
    def setUp(self) -> None:
        self.synth = make_synthetic_c32(seed=7)
        self.svds, _ = mod.compute_donor_svd(self.synth)

    def test_exact_rank_r_svd_truncation_error(self) -> None:
        for r in (1, 2, 4, 8, 16):
            trunc = mod.build_svd_truncation(self.synth, self.svds, rank=r)
            np.testing.assert_array_equal(trunc[mod.DELTA_QUERY_KEY], self.synth[mod.DELTA_QUERY_KEY])
            # Spot check across all 3 projection types and multiple layers.
            for layer in (6, 11, 17):
                for proj in mod.PROJS:
                    k = mod.gate_key(layer, "q", proj)
                    orig = self.synth[k].astype(np.float64)
                    rec = trunc[k].astype(np.float64)
                    _, s, _ = self.svds[k]
                    err_sq = float(np.sum((orig - rec) ** 2))
                    tail_sq = float(np.sum(s[r:] ** 2))
                    rel_err = abs(err_sq - tail_sq) / max(tail_sq, 1e-12)
                    self.assertLess(rel_err, 1e-5, f"r={r} {k}: err_sq={err_sq}, tail_sq={tail_sq}")

    def test_derangement_zero_fixed_points(self) -> None:
        rng = np.random.default_rng(2026)
        for n in (4, 12):
            for _ in range(50):
                p = mod.make_derangement(rng, n)
                self.assertEqual(sorted(p), list(range(n)))
                self.assertTrue(all(v != i for i, v in enumerate(p)))

    def test_perm_layers_preserves_norms_and_has_no_fixed_layer(self) -> None:
        out, meta = mod.build_perm_layers(self.synth, seed=4090)
        perm = meta["perm_indices"]
        self.assertTrue(all(p != i for i, p in enumerate(perm)))
        self.assertAlmostEqual(
            mod.total_frobenius_norm(out), mod.total_frobenius_norm(self.synth), places=5
        )
        # Exact multiset of layer matrix Frobenius norms and singular spectra preserved.
        for port in mod.PORTS:
            for proj in mod.PROJS:
                orig_norms = sorted(
                    float(np.linalg.norm(self.synth[mod.gate_key(l, port, proj)]))
                    for l in mod.CORE_LAYERS
                )
                perm_norms = sorted(
                    float(np.linalg.norm(out[mod.gate_key(l, port, proj)]))
                    for l in mod.CORE_LAYERS
                )
                np.testing.assert_allclose(perm_norms, orig_norms, rtol=1e-6, atol=1e-7)
        for li in range(len(mod.CORE_LAYERS)):
            np.testing.assert_array_equal(
                out[mod.DELTA_QUERY_KEY][li], self.synth[mod.DELTA_QUERY_KEY][perm[li]]
            )

    def test_perm_ports_preserves_norms_and_has_no_fixed_port(self) -> None:
        out, meta = mod.build_perm_ports(self.synth, seed=4091)
        self.assertAlmostEqual(
            mod.total_frobenius_norm(out), mod.total_frobenius_norm(self.synth), places=5
        )
        for li, layer in enumerate(mod.CORE_LAYERS):
            mapping = meta["per_layer_mapping_dst_from_src"][f"L{layer:02d}"]
            for dst_port, src_port in mapping.items():
                self.assertNotEqual(dst_port, src_port)
                dst_p_idx = mod.PORTS.index(dst_port)
                src_p_idx = mod.PORTS.index(src_port)
                np.testing.assert_array_equal(
                    out[mod.DELTA_QUERY_KEY][li, dst_p_idx],
                    self.synth[mod.DELTA_QUERY_KEY][li, src_p_idx],
                )
                for proj in mod.PROJS:
                    np.testing.assert_array_equal(
                        out[mod.gate_key(layer, dst_port, proj)],
                        self.synth[mod.gate_key(layer, src_port, proj)],
                    )

    def test_rand_ortho_matched_svd_preserves_exact_spectrum(self) -> None:
        out, meta = mod.build_rand_ortho_matched_svd(self.synth, self.svds, seed=4092)
        self.assertLess(meta["max_gate_sv_rel_err_after_f32_cast"], 1e-5)
        self.assertLess(meta["max_delta_query_layer_sv_rel_err_after_f32_cast"], 1e-5)
        self.assertAlmostEqual(
            mod.total_frobenius_norm(out), mod.total_frobenius_norm(self.synth), places=5
        )
        # Check orthogonality to original direction (random high-dim cosine near 0).
        cos_all = mod.cosine_similarity_f64(
            np.concatenate([out[k].ravel() for k in sorted(out)]),
            np.concatenate([self.synth[k].ravel() for k in sorted(self.synth)]),
        )
        self.assertLess(abs(cos_all), 0.05)


class TestExportedWeights(unittest.TestCase):
    """Validate real exported `.safetensors` files when C32_WEIGHTS_DIR is set."""

    def setUp(self) -> None:
        env_dir = os.environ.get("C32_WEIGHTS_DIR")
        self.weights_dir = Path(env_dir) if env_dir else None
        self.manifest_path = TOOL_DIR / "weights_manifest.json"
        self.audit_path = TOOL_DIR / "spectral_audit.json"

    def test_exported_artifacts_and_manifest(self) -> None:
        if self.weights_dir is None:
            self.skipTest("C32_WEIGHTS_DIR not set")
        self.assertTrue(self.weights_dir.is_dir(), f"Missing weights dir: {self.weights_dir}")
        self.assertTrue(self.manifest_path.is_file(), "Missing weights_manifest.json")
        self.assertTrue(self.audit_path.is_file(), "Missing spectral_audit.json")

        manifest = json.loads(self.manifest_path.read_text(encoding="utf-8"))
        audit = json.loads(self.audit_path.read_text(encoding="utf-8"))
        variants = manifest["variants"]
        expected_names = {
            "c32_s4090_svd_r1.safetensors",
            "c32_s4090_svd_r2.safetensors",
            "c32_s4090_svd_r4.safetensors",
            "c32_s4090_svd_r8.safetensors",
            "c32_s4090_svd_r16.safetensors",
            "c32_s4090_gates_only.safetensors",
            "c32_s4090_query_only.safetensors",
            "c32_s4090_up_gates_only.safetensors",
            "c32_ensemble_3seed.safetensors",
            "c32_s4090_perm_layers.safetensors",
            "c32_s4090_perm_ports.safetensors",
            "c32_s4090_rand_ortho_matched_svd.safetensors",
        }
        got_names = {v["filename"] for v in variants}
        self.assertEqual(got_names, expected_names)

        s4090_frob_all = audit["spectral_reports"]["s4090"]["total_frobenius_norm_all_145"]
        s4090_frob_gates = audit["spectral_reports"]["s4090"]["total_frobenius_norm_gates_144"]
        s4090_frob_dq = audit["spectral_reports"]["s4090"]["delta_query"]["frobenius_norm"]

        by_name = {v["filename"]: v for v in variants}
        # Exact norm preservation for negative controls
        for ctrl in (
            "c32_s4090_perm_layers.safetensors",
            "c32_s4090_perm_ports.safetensors",
            "c32_s4090_rand_ortho_matched_svd.safetensors",
        ):
            self.assertAlmostEqual(
                by_name[ctrl]["frobenius_norm_all_145"], s4090_frob_all, delta=1e-4, msg=ctrl
            )

        # Component ablations
        self.assertEqual(by_name["c32_s4090_gates_only.safetensors"]["frobenius_norm_delta_query"], 0.0)
        self.assertAlmostEqual(
            by_name["c32_s4090_gates_only.safetensors"]["frobenius_norm_gates_144"], s4090_frob_gates, delta=1e-5
        )
        self.assertEqual(by_name["c32_s4090_query_only.safetensors"]["frobenius_norm_gates_144"], 0.0)
        self.assertAlmostEqual(
            by_name["c32_s4090_query_only.safetensors"]["frobenius_norm_delta_query"], s4090_frob_dq, delta=1e-5
        )

        # File integrity, schema, SHA-256, and targeted invariants across every exported file
        for v in variants:
            fn = v["filename"]
            p = self.weights_dir / fn
            sha_p = self.weights_dir / (fn + ".sha256")
            self.assertTrue(p.is_file(), f"Missing {fn}")
            self.assertTrue(sha_p.is_file(), f"Missing {fn}.sha256")
            self.assertEqual(p.stat().st_size, v["bytes"])
            self.assertEqual(sha_p.read_text(encoding="utf-8").strip().split()[0], v["sha256"])

            tensors, meta, actual_sha = mod.read_safetensors_f32(p)
            self.assertIsNone(meta)
            self.assertEqual(actual_sha, v["sha256"], f"SHA mismatch on {fn}")
            mod.validate_c32_schema(tensors, fn)

            # Check header 8-byte alignment
            hdr_len = int.from_bytes(p.read_bytes()[:8], "little")
            self.assertEqual(hdr_len % 8, 0, f"Unaligned header in {fn}")

            if fn.startswith("c32_s4090_svd_r"):
                r = int(fn.removeprefix("c32_s4090_svd_r").removesuffix(".safetensors"))
                # Verify exact rank <= r numerically on a representative set of matrices
                for layer in (6, 12, 17):
                    for proj in mod.PROJS:
                        s = np.linalg.svd(
                            tensors[mod.gate_key(layer, "v", proj)].astype(np.float64),
                            compute_uv=False,
                        )
                        tail_ratio = float(np.linalg.norm(s[r:]) / max(float(s[0]), 1e-12))
                        self.assertLess(tail_ratio, 1e-5, f"{fn} L{layer} v {proj}: tail_ratio={tail_ratio}")
            elif fn == "c32_s4090_up_gates_only.safetensors":
                for k, arr in tensors.items():
                    if k != mod.DELTA_QUERY_KEY and mod.parse_gate_key(k)[2] == "down_proj":
                        self.assertEqual(float(np.linalg.norm(arr)), 0.0, f"Expected zero down_proj: {k}")

        # Verify derangements recorded in manifest have zero fixed points
        pl_perm = by_name["c32_s4090_perm_layers.safetensors"]["details"]["perm_indices"]
        self.assertTrue(all(idx != val for idx, val in enumerate(pl_perm)))
        pp_map = by_name["c32_s4090_perm_ports.safetensors"]["details"]["per_layer_mapping_dst_from_src"]
        for layer_key, mapping in pp_map.items():
            for dst, src in mapping.items():
                self.assertNotEqual(dst, src, f"{layer_key}: fixed port {dst}")

        # Verify exact spectrum preservation in rand_ortho_matched_svd against s4090 audit report
        ro_tensors, _, _ = mod.read_safetensors_f32(self.weights_dir / "c32_s4090_rand_ortho_matched_svd.safetensors")
        s4090_per = audit["spectral_reports"]["s4090"]["per_tensor"]
        for k in (
            mod.gate_key(6, "q", "down_proj"),
            mod.gate_key(11, "v", "forget_gate_proj"),
            mod.gate_key(17, "mlp", "message_gate_proj"),
        ):
            s = np.linalg.svd(ro_tensors[k].astype(np.float64), compute_uv=False)
            np.testing.assert_allclose(
                s[:8], s4090_per[k]["top8_singular_values"], rtol=1e-4, atol=1e-6
            )


def main() -> int:
    unittest.main(verbosity=2)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

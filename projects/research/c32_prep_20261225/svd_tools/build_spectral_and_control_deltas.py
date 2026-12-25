#!/usr/bin/env python3
"""CPU spectral analysis and C32 delta variant generator.

Reads read-only Inkling C32 controller delta `.safetensors` checkpoints using a
zero-dependency pure-Python/NumPy safetensors reader/writer, performs exact
float64 SVD spectral and cross-seed subspace audits across all 144 MessageGate
matrices, and exports verified low-rank truncations, component ablations, a
3-seed ensemble, and norm-/spectrum-preserving negative controls.

Privacy note: pass input/output paths exclusively via CLI flags so generated
manifests contain only basenames, hashes, shapes, and numerical metrics.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import struct
import sys
from pathlib import Path
from typing import Any

import numpy as np

CORE_LAYERS: tuple[int, ...] = tuple(range(6, 18))
PORTS: tuple[str, ...] = ("q", "k", "v", "mlp")
PROJS: tuple[str, ...] = ("down_proj", "forget_gate_proj", "message_gate_proj")
DELTA_QUERY_KEY = "model.message_input.delta_query"
DELTA_QUERY_SHAPE = (12, 4, 2304)
EXPECTED_NUM_KEYS = 145
EXPECTED_NUM_GATE_KEYS = 144
ENERGY_RANKS: tuple[int, ...] = (1, 2, 4, 8, 16, 32)
DEFAULT_EXPORT_RANKS: tuple[int, ...] = (1, 2, 4, 8, 16)

EXPECTED_DONORS: dict[str, tuple[str, str]] = {
    "s4090": (
        "g3b_ctrl_c32_kl_best_delta.safetensors",
        "cae89f52bb93fabd632b542cf478f56c6245cbb77f6fd7cb3bde93a9c04ecc9a",
    ),
    "s4091": (
        "g3b_ctrl_c32_kl_s4091_best_delta.safetensors",
        "bc3fafad064d1a659512d5777a7b7b3ca54f3375b2a3950a2cfdeaf1431a4c70",
    ),
    "s4092": (
        "g3b_ctrl_c32_kl_s4092_best_delta.safetensors",
        "b0b77f1a9c73d40a2c0885b060b6335750034f135dc3afedadd63eeb544d32b4",
    ),
}

OPTIONAL_DONORS: dict[str, str] = {
    "c32_hard": "g3b_ctrl_c32_hard_best_delta.safetensors",
    "c22_hard": "g3b_ctrl_c22_hard_best_delta.safetensors",
}


def expected_schema() -> dict[str, tuple[int, ...]]:
    """Return the exact 145-key C32 controller delta schema."""
    schema: dict[str, tuple[int, ...]] = {}
    for layer in CORE_LAYERS:
        for port in PORTS:
            for proj in PROJS:
                key = f"model.layers.{layer}.{port}_message_gate.{proj}.delta"
                shape = (64, 4608) if proj == "down_proj" else (2304, 64)
                schema[key] = shape
    schema[DELTA_QUERY_KEY] = DELTA_QUERY_SHAPE
    return schema


def gate_key(layer: int, port: str, proj: str) -> str:
    return f"model.layers.{layer}.{port}_message_gate.{proj}.delta"


def parse_gate_key(key: str) -> tuple[int, str, str]:
    # model.layers.{layer}.{port}_message_gate.{proj}.delta
    parts = key.split(".")
    if len(parts) != 6 or parts[0] != "model" or parts[1] != "layers" or parts[5] != "delta":
        raise ValueError(f"Unexpected gate tensor key format: {key}")
    layer = int(parts[2])
    port_part = parts[3]
    if not port_part.endswith("_message_gate"):
        raise ValueError(f"Unexpected gate module suffix: {key}")
    port = port_part[: -len("_message_gate")]
    proj = parts[4]
    return layer, port, proj


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def read_safetensors_f32(path: Path) -> tuple[dict[str, np.ndarray], dict[str, str] | None, str]:
    """Read an F32 safetensors file without external dependencies.

    Returns (tensors_dict, metadata_or_none, sha256_hex).
    """
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if len(raw) < 8:
        raise ValueError(f"{path.name}: file too short ({len(raw)} bytes)")
    header_len = struct.unpack_from("<Q", raw, 0)[0]
    data_start = 8 + header_len
    if data_start > len(raw):
        raise ValueError(f"{path.name}: header_len {header_len} exceeds file size {len(raw)}")
    header_bytes = raw[8:data_start]
    header = json.loads(header_bytes.decode("utf-8"))
    if not isinstance(header, dict):
        raise ValueError(f"{path.name}: header is not a JSON object")

    metadata = header.pop("__metadata__", None)
    data_buf = memoryview(raw)[data_start:]
    data_len = len(data_buf)

    spans: list[tuple[int, int, str]] = []
    tensors: dict[str, np.ndarray] = {}
    for key, info in header.items():
        dtype = info.get("dtype")
        if dtype != "F32":
            raise ValueError(f"{path.name}:{key}: expected dtype F32, got {dtype!r}")
        shape = tuple(int(d) for d in info["shape"])
        begin, end = info["data_offsets"]
        if not (0 <= begin <= end <= data_len):
            raise ValueError(f"{path.name}:{key}: invalid data_offsets [{begin}, {end}] for data_len={data_len}")
        expected_nbytes = math.prod(shape) * 4
        if end - begin != expected_nbytes:
            raise ValueError(
                f"{path.name}:{key}: byte span {end - begin} != expected {expected_nbytes} for shape {shape}"
            )
        arr = np.frombuffer(data_buf[begin:end], dtype=np.dtype("<f4")).reshape(shape).copy()
        tensors[key] = arr
        spans.append((begin, end, key))

    spans.sort()
    cursor = 0
    for begin, end, key in spans:
        if begin != cursor:
            raise ValueError(f"{path.name}:{key}: non-contiguous offset {begin}, expected {cursor}")
        cursor = end
    if cursor != data_len:
        raise ValueError(f"{path.name}: trailing bytes in payload ({data_len - cursor})")

    return tensors, metadata, digest


def write_safetensors_f32(
    path: Path,
    tensors: dict[str, np.ndarray],
    metadata: dict[str, str] | None = None,
    write_sha256: bool = True,
) -> tuple[str, int]:
    """Write F32 tensors in canonical safetensors format with 8-byte header alignment."""
    path.parent.mkdir(parents=True, exist_ok=True)
    header: dict[str, Any] = {}
    if metadata is not None:
        header["__metadata__"] = metadata

    payload_parts: list[bytes] = []
    offset = 0
    for key in sorted(tensors.keys()):
        arr = np.ascontiguousarray(tensors[key], dtype=np.dtype("<f4"))
        if not np.isfinite(arr).all():
            raise ValueError(f"{path.name}:{key}: contains NaN or Inf values")
        raw = arr.tobytes(order="C")
        end = offset + len(raw)
        header[key] = {
            "dtype": "F32",
            "shape": list(arr.shape),
            "data_offsets": [offset, end],
        }
        payload_parts.append(raw)
        offset = end

    header_json = json.dumps(header, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    pad = (-len(header_json)) % 8
    if pad:
        header_json += b" " * pad
    header_prefix = struct.pack("<Q", len(header_json))

    tmp_path = path.with_suffix(path.suffix + ".tmp")
    h = hashlib.sha256()
    total_bytes = 0
    with tmp_path.open("wb") as f:
        for chunk in (header_prefix, header_json):
            f.write(chunk)
            h.update(chunk)
            total_bytes += len(chunk)
        for part in payload_parts:
            f.write(part)
            h.update(part)
            total_bytes += len(part)
    os.replace(tmp_path, path)
    digest = h.hexdigest()

    if write_sha256:
        sha_path = path.with_name(path.name + ".sha256")
        sha_path.write_text(f"{digest}  {path.name}\n", encoding="utf-8")

    return digest, total_bytes


def validate_c32_schema(tensors: dict[str, np.ndarray], label: str) -> None:
    """Validate exact 145-key schema, shapes, float32 dtype, and finiteness."""
    schema = expected_schema()
    got_keys = set(tensors.keys())
    exp_keys = set(schema.keys())
    if got_keys != exp_keys:
        missing = sorted(exp_keys - got_keys)
        extra = sorted(got_keys - exp_keys)
        raise ValueError(f"{label}: schema key mismatch (missing={len(missing)}, extra={len(extra)})")
    for key, exp_shape in schema.items():
        arr = tensors[key]
        if arr.dtype != np.dtype("<f4") and arr.dtype != np.float32:
            raise ValueError(f"{label}:{key}: expected float32, got {arr.dtype}")
        if arr.shape != exp_shape:
            raise ValueError(f"{label}:{key}: expected shape {exp_shape}, got {arr.shape}")
        if not np.isfinite(arr).all():
            raise ValueError(f"{label}:{key}: non-finite values detected")


def haar_orthonormal(rng: np.random.Generator, rows: int, cols: int) -> np.ndarray:
    """Draw a Haar-distributed orthonormal frame of shape (rows, cols), rows >= cols."""
    if rows < cols:
        raise ValueError(f"Expected rows >= cols, got ({rows}, {cols})")
    g = rng.standard_normal((rows, cols), dtype=np.float64)
    q, r = np.linalg.qr(g, mode="reduced")
    diag = np.diag(r)
    signs = np.where(diag < 0.0, -1.0, 1.0)
    q *= signs[np.newaxis, :]
    return q


def make_derangement(rng: np.random.Generator, n: int) -> list[int]:
    """Generate a uniform random derangement (permutation with zero fixed points)."""
    if n < 2:
        raise ValueError(f"Derangement requires n >= 2, got {n}")
    while True:
        perm = rng.permutation(n).tolist()
        if all(p != i for i, p in enumerate(perm)):
            return perm


def svd_metrics_from_singular_values(s: np.ndarray) -> dict[str, Any]:
    """Compute exact spectral metrics from singular values sorted descending."""
    s64 = np.asarray(s, dtype=np.float64)
    s2 = s64 * s64
    total_energy = float(np.sum(s2))
    frob = math.sqrt(total_energy)
    spec = float(s64[0]) if s64.size else 0.0
    if total_energy > 0.0 and spec > 0.0:
        stable_rank = float(total_energy / (spec * spec))
        p = s2 / total_energy
        pos = p[p > 0.0]
        shannon_eff_rank = float(math.exp(-float(np.sum(pos * np.log(pos)))))
        cum_energy = {
            f"r{r}": float(np.sum(s2[:r]) / total_energy)
            for r in ENERGY_RANKS
            if r <= s64.size
        }
    else:
        stable_rank = 0.0
        shannon_eff_rank = 0.0
        cum_energy = {f"r{r}": 0.0 for r in ENERGY_RANKS if r <= s64.size}
    return {
        "frobenius_norm": frob,
        "spectral_norm": spec,
        "stable_rank": stable_rank,
        "shannon_effective_rank": shannon_eff_rank,
        "cum_energy": cum_energy,
        "top8_singular_values": [float(v) for v in s64[:8]],
    }


def summarize_values(vals: list[float]) -> dict[str, float]:
    arr = np.asarray(vals, dtype=np.float64)
    return {
        "count": int(arr.size),
        "mean": float(np.mean(arr)),
        "median": float(np.median(arr)),
        "std": float(np.std(arr)),
        "min": float(np.min(arr)),
        "max": float(np.max(arr)),
    }


def cosine_similarity_f64(a: np.ndarray, b: np.ndarray) -> float:
    a64 = np.asarray(a, dtype=np.float64).ravel()
    b64 = np.asarray(b, dtype=np.float64).ravel()
    na = float(np.linalg.norm(a64))
    nb = float(np.linalg.norm(b64))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return float(np.dot(a64, b64) / (na * nb))


def subspace_overlap(basis_a: np.ndarray, basis_b: np.ndarray, k: int = 4) -> float:
    """Compute ||basis_a[:, :k]^T @ basis_b[:, :k]||_F^2 / k."""
    ua = basis_a[:, :k]
    ub = basis_b[:, :k]
    m = ua.T @ ub
    return float(np.sum(m * m) / k)


def total_frobenius_norm(tensors: dict[str, np.ndarray], keys: list[str] | None = None) -> float:
    target_keys = sorted(tensors.keys()) if keys is None else keys
    total_sq = 0.0
    for k in target_keys:
        a = tensors[k].astype(np.float64)
        total_sq += float(np.sum(a * a))
    return math.sqrt(total_sq)


def compute_donor_svd(
    tensors: dict[str, np.ndarray],
) -> tuple[dict[str, tuple[np.ndarray, np.ndarray, np.ndarray]], dict[str, Any]]:
    """Compute exact float64 SVD for all 144 gate matrices and return metrics."""
    svds: dict[str, tuple[np.ndarray, np.ndarray, np.ndarray]] = {}
    per_tensor: dict[str, Any] = {}
    for layer in CORE_LAYERS:
        for port in PORTS:
            for proj in PROJS:
                key = gate_key(layer, port, proj)
                mat = tensors[key].astype(np.float64)
                u, s, vt = np.linalg.svd(mat, full_matrices=False)
                svds[key] = (u, s, vt)
                metrics = svd_metrics_from_singular_values(s)
                metrics["layer"] = layer
                metrics["port"] = port
                metrics["proj"] = proj
                metrics["shape"] = list(mat.shape)
                per_tensor[key] = metrics

    dq = tensors[DELTA_QUERY_KEY].astype(np.float64)
    dq_frob = float(np.linalg.norm(dq))
    dq_layer_frobs = {f"L{CORE_LAYERS[i]:02d}": float(np.linalg.norm(dq[i])) for i in range(len(CORE_LAYERS))}
    gate_keys = sorted(per_tensor.keys())
    gate_total_frob = math.sqrt(sum(per_tensor[k]["frobenius_norm"] ** 2 for k in gate_keys))
    all_total_frob = math.sqrt(gate_total_frob ** 2 + dq_frob ** 2)

    def agg(subset_keys: list[str]) -> dict[str, Any]:
        out: dict[str, Any] = {
            "frobenius_norm": summarize_values([per_tensor[k]["frobenius_norm"] for k in subset_keys]),
            "spectral_norm": summarize_values([per_tensor[k]["spectral_norm"] for k in subset_keys]),
            "stable_rank": summarize_values([per_tensor[k]["stable_rank"] for k in subset_keys]),
            "shannon_effective_rank": summarize_values([per_tensor[k]["shannon_effective_rank"] for k in subset_keys]),
            "cum_energy": {
                f"r{r}": summarize_values([per_tensor[k]["cum_energy"][f"r{r}"] for k in subset_keys])
                for r in ENERGY_RANKS
            },
        }
        return out

    by_proj = {
        proj: agg([k for k in gate_keys if per_tensor[k]["proj"] == proj])
        for proj in PROJS
    }
    by_port = {
        port: agg([k for k in gate_keys if per_tensor[k]["port"] == port])
        for port in PORTS
    }
    by_layer = {
        f"L{layer:02d}": agg([k for k in gate_keys if per_tensor[k]["layer"] == layer])
        for layer in CORE_LAYERS
    }

    report = {
        "total_frobenius_norm_all_145": all_total_frob,
        "total_frobenius_norm_gates_144": gate_total_frob,
        "delta_query": {
            "shape": list(DELTA_QUERY_SHAPE),
            "frobenius_norm": dq_frob,
            "energy_fraction_of_total": float((dq_frob ** 2) / (all_total_frob ** 2)) if all_total_frob > 0 else 0.0,
            "per_layer_frobenius_norm": dq_layer_frobs,
        },
        "summary_all_144": agg(gate_keys),
        "summary_by_proj": by_proj,
        "summary_by_port": by_port,
        "summary_by_layer": by_layer,
        "per_tensor": per_tensor,
    }
    return svds, report


def compute_pairwise_comparison(
    name_a: str,
    tensors_a: dict[str, np.ndarray],
    svds_a: dict[str, tuple[np.ndarray, np.ndarray, np.ndarray]],
    name_b: str,
    tensors_b: dict[str, np.ndarray],
    svds_b: dict[str, tuple[np.ndarray, np.ndarray, np.ndarray]],
    include_per_tensor: bool = True,
) -> dict[str, Any]:
    """Compare two donor checkpoints by cosine similarity and top-4 subspace overlap."""
    gate_keys = sorted(svds_a.keys())
    per_tensor: dict[str, Any] = {}

    dot_gates = 0.0
    na_gates_sq = 0.0
    nb_gates_sq = 0.0

    for k in gate_keys:
        a = tensors_a[k].astype(np.float64)
        b = tensors_b[k].astype(np.float64)
        dot_ab = float(np.sum(a * b))
        na_sq = float(np.sum(a * a))
        nb_sq = float(np.sum(b * b))
        dot_gates += dot_ab
        na_gates_sq += na_sq
        nb_gates_sq += nb_sq
        cos = float(dot_ab / math.sqrt(na_sq * nb_sq)) if (na_sq > 0 and nb_sq > 0) else 0.0
        ua, _, vta = svds_a[k]
        ub, _, vtb = svds_b[k]
        ov_u = subspace_overlap(ua, ub, k=4)
        ov_v = subspace_overlap(vta.T, vtb.T, k=4)
        layer, port, proj = parse_gate_key(k)
        per_tensor[k] = {
            "layer": layer,
            "port": port,
            "proj": proj,
            "cosine": cos,
            "top4_left_subspace_overlap_u": ov_u,
            "top4_right_subspace_overlap_v": ov_v,
        }

    dq_a = tensors_a[DELTA_QUERY_KEY].astype(np.float64)
    dq_b = tensors_b[DELTA_QUERY_KEY].astype(np.float64)
    dq_dot = float(np.sum(dq_a * dq_b))
    dq_na_sq = float(np.sum(dq_a * dq_a))
    dq_nb_sq = float(np.sum(dq_b * dq_b))
    dq_cos = float(dq_dot / math.sqrt(dq_na_sq * dq_nb_sq)) if (dq_na_sq > 0 and dq_nb_sq > 0) else 0.0

    global_gates_cos = float(dot_gates / math.sqrt(na_gates_sq * nb_gates_sq))
    global_all_cos = float((dot_gates + dq_dot) / math.sqrt((na_gates_sq + dq_na_sq) * (nb_gates_sq + dq_nb_sq)))

    def agg_pair(subset: list[str]) -> dict[str, Any]:
        return {
            "cosine": summarize_values([per_tensor[k]["cosine"] for k in subset]),
            "top4_left_subspace_overlap_u": summarize_values(
                [per_tensor[k]["top4_left_subspace_overlap_u"] for k in subset]
            ),
            "top4_right_subspace_overlap_v": summarize_values(
                [per_tensor[k]["top4_right_subspace_overlap_v"] for k in subset]
            ),
        }

    result: dict[str, Any] = {
        "pair": f"{name_a}_vs_{name_b}",
        "global_cosine_all_145": global_all_cos,
        "global_cosine_gates_144": global_gates_cos,
        "delta_query_cosine": dq_cos,
        "summary_all_144": agg_pair(gate_keys),
        "summary_by_proj": {
            proj: agg_pair([k for k in gate_keys if per_tensor[k]["proj"] == proj])
            for proj in PROJS
        },
        "summary_by_port": {
            port: agg_pair([k for k in gate_keys if per_tensor[k]["port"] == port])
            for port in PORTS
        },
    }
    if include_per_tensor:
        result["per_tensor"] = per_tensor
    return result


def build_svd_truncation(
    base_tensors: dict[str, np.ndarray],
    base_svds: dict[str, tuple[np.ndarray, np.ndarray, np.ndarray]],
    rank: int,
) -> dict[str, np.ndarray]:
    out: dict[str, np.ndarray] = {}
    for key, arr in base_tensors.items():
        if key == DELTA_QUERY_KEY:
            out[key] = arr.copy()
        else:
            u, s, vt = base_svds[key]
            recon = (u[:, :rank] * s[:rank]) @ vt[:rank, :]
            out[key] = recon.astype(np.float32)
    return out


def build_gates_only(base_tensors: dict[str, np.ndarray]) -> dict[str, np.ndarray]:
    out = {k: v.copy() for k, v in base_tensors.items()}
    out[DELTA_QUERY_KEY] = np.zeros_like(base_tensors[DELTA_QUERY_KEY], dtype=np.float32)
    return out


def build_query_only(base_tensors: dict[str, np.ndarray]) -> dict[str, np.ndarray]:
    out: dict[str, np.ndarray] = {}
    for k, v in base_tensors.items():
        if k == DELTA_QUERY_KEY:
            out[k] = v.copy()
        else:
            out[k] = np.zeros_like(v, dtype=np.float32)
    return out


def build_up_gates_only(base_tensors: dict[str, np.ndarray]) -> dict[str, np.ndarray]:
    out: dict[str, np.ndarray] = {}
    for k, v in base_tensors.items():
        if k == DELTA_QUERY_KEY:
            out[k] = v.copy()
        else:
            _, _, proj = parse_gate_key(k)
            out[k] = np.zeros_like(v, dtype=np.float32) if proj == "down_proj" else v.copy()
    return out


def build_ensemble_3seed(
    donors: dict[str, dict[str, np.ndarray]],
) -> dict[str, np.ndarray]:
    t0, t1, t2 = donors["s4090"], donors["s4091"], donors["s4092"]
    out: dict[str, np.ndarray] = {}
    for k in sorted(t0.keys()):
        avg = (
            t0[k].astype(np.float64)
            + t1[k].astype(np.float64)
            + t2[k].astype(np.float64)
        ) / 3.0
        out[k] = avg.astype(np.float32)
    return out


def build_perm_layers(
    base_tensors: dict[str, np.ndarray],
    seed: int = 4090,
) -> tuple[dict[str, np.ndarray], dict[str, Any]]:
    rng = np.random.default_rng(seed)
    perm = make_derangement(rng, len(CORE_LAYERS))
    out: dict[str, np.ndarray] = {}
    for dst_idx, dst_layer in enumerate(CORE_LAYERS):
        src_layer = CORE_LAYERS[perm[dst_idx]]
        for port in PORTS:
            for proj in PROJS:
                out[gate_key(dst_layer, port, proj)] = base_tensors[
                    gate_key(src_layer, port, proj)
                ].copy()
    out[DELTA_QUERY_KEY] = base_tensors[DELTA_QUERY_KEY][perm].copy()
    meta = {
        "seed": seed,
        "layer_mapping_dst_from_src": {
            f"L{CORE_LAYERS[dst]:02d}": f"L{CORE_LAYERS[src]:02d}"
            for dst, src in enumerate(perm)
        },
        "perm_indices": perm,
    }
    return out, meta


def build_perm_ports(
    base_tensors: dict[str, np.ndarray],
    seed: int = 4091,
) -> tuple[dict[str, np.ndarray], dict[str, Any]]:
    rng = np.random.default_rng(seed)
    out: dict[str, np.ndarray] = {}
    dq_out = np.empty_like(base_tensors[DELTA_QUERY_KEY], dtype=np.float32)
    layer_perms: dict[str, Any] = {}
    for li, layer in enumerate(CORE_LAYERS):
        perm = make_derangement(rng, len(PORTS))
        layer_perms[f"L{layer:02d}"] = {
            PORTS[dst]: PORTS[src] for dst, src in enumerate(perm)
        }
        for dst_p_idx, dst_port in enumerate(PORTS):
            src_port = PORTS[perm[dst_p_idx]]
            for proj in PROJS:
                out[gate_key(layer, dst_port, proj)] = base_tensors[
                    gate_key(layer, src_port, proj)
                ].copy()
        dq_out[li] = base_tensors[DELTA_QUERY_KEY][li, perm].copy()
    out[DELTA_QUERY_KEY] = dq_out
    meta = {
        "seed": seed,
        "port_order": list(PORTS),
        "per_layer_mapping_dst_from_src": layer_perms,
    }
    return out, meta


def build_rand_ortho_matched_svd(
    base_tensors: dict[str, np.ndarray],
    base_svds: dict[str, tuple[np.ndarray, np.ndarray, np.ndarray]],
    seed: int = 4092,
) -> tuple[dict[str, np.ndarray], dict[str, Any]]:
    """Randomize singular vectors with Haar-orthonormal frames preserving exact SVD spectra."""
    rng = np.random.default_rng(seed)
    out: dict[str, np.ndarray] = {}
    max_sv_rel_err = 0.0
    for key in sorted(base_svds.keys()):
        _, s, _ = base_svds[key]
        m, n = base_tensors[key].shape
        k = s.size
        q_u = haar_orthonormal(rng, m, k)
        q_v = haar_orthonormal(rng, n, k)
        mat = ((q_u * s) @ q_v.T).astype(np.float32)
        out[key] = mat
        s_check = np.linalg.svd(mat.astype(np.float64), compute_uv=False)
        rel_err = float(np.linalg.norm(s_check - s) / np.linalg.norm(s))
        if rel_err > max_sv_rel_err:
            max_sv_rel_err = rel_err

    # Also match per-layer delta_query [4, 2304] singular spectrum via Haar-orthonormal frames.
    dq_orig = base_tensors[DELTA_QUERY_KEY].astype(np.float64)
    dq_new = np.empty_like(dq_orig, dtype=np.float32)
    max_dq_sv_rel_err = 0.0
    for li in range(dq_orig.shape[0]):
        mat = dq_orig[li]  # (4, 2304)
        _, s, _ = np.linalg.svd(mat, full_matrices=False)
        q_u = haar_orthonormal(rng, mat.shape[0], s.size)
        q_v = haar_orthonormal(rng, mat.shape[1], s.size)
        rand_mat = ((q_u * s) @ q_v.T).astype(np.float32)
        dq_new[li] = rand_mat
        s_check = np.linalg.svd(rand_mat.astype(np.float64), compute_uv=False)
        rel_err = float(np.linalg.norm(s_check - s) / np.linalg.norm(s))
        if rel_err > max_dq_sv_rel_err:
            max_dq_sv_rel_err = rel_err
    out[DELTA_QUERY_KEY] = dq_new

    meta = {
        "seed": seed,
        "gate_matrices_method": "Haar-orthonormal QR (Mezzadri sign-fix) with exact float64 singular values",
        "delta_query_method": "Per-layer [4, 2304] Haar-orthonormal QR with exact float64 singular values",
        "max_gate_sv_rel_err_after_f32_cast": max_sv_rel_err,
        "max_delta_query_layer_sv_rel_err_after_f32_cast": max_dq_sv_rel_err,
    }
    return out, meta


def verify_companion_sha(path: Path, actual_digest: str) -> bool | None:
    sha_path = path.with_name(path.name + ".sha256")
    if not sha_path.exists():
        return None
    expected = sha_path.read_text(encoding="utf-8").strip().split()[0]
    return expected == actual_digest


def summarize_variant(
    filename: str,
    digest: str,
    nbytes: int,
    description: str,
    tensors: dict[str, np.ndarray],
    base_tensors: dict[str, np.ndarray],
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    gate_keys = sorted(k for k in tensors.keys() if k != DELTA_QUERY_KEY)
    frob_all = total_frobenius_norm(tensors)
    frob_gates = total_frobenius_norm(tensors, gate_keys)
    frob_dq = float(np.linalg.norm(tensors[DELTA_QUERY_KEY].astype(np.float64)))
    base_frob_all = total_frobenius_norm(base_tensors)
    base_frob_gates = total_frobenius_norm(base_tensors, gate_keys)

    diff_sq = 0.0
    dot_all = 0.0
    for k in sorted(tensors.keys()):
        a = tensors[k].astype(np.float64)
        b = base_tensors[k].astype(np.float64)
        diff_sq += float(np.sum((a - b) ** 2))
        dot_all += float(np.sum(a * b))
    diff_frob = math.sqrt(diff_sq)
    cos_to_s4090 = float(dot_all / (frob_all * base_frob_all)) if (frob_all > 0 and base_frob_all > 0) else 0.0

    entry: dict[str, Any] = {
        "filename": filename,
        "sha256": digest,
        "bytes": nbytes,
        "num_keys": len(tensors),
        "dtype": "F32",
        "description": description,
        "frobenius_norm_all_145": frob_all,
        "frobenius_norm_gates_144": frob_gates,
        "frobenius_norm_delta_query": frob_dq,
        "norm_ratio_vs_s4090_all": float(frob_all / base_frob_all) if base_frob_all > 0 else 0.0,
        "energy_ratio_vs_s4090_gates": float((frob_gates ** 2) / (base_frob_gates ** 2)) if base_frob_gates > 0 else 0.0,
        "rel_l2_diff_vs_s4090": float(diff_frob / base_frob_all) if base_frob_all > 0 else 0.0,
        "global_cosine_vs_s4090": cos_to_s4090,
    }
    if extra:
        entry["details"] = extra
    return entry


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="C32 CPU spectral audit & control delta generator")
    p.add_argument("--donor-dir", type=Path, required=True, help="Read-only directory containing donor .safetensors files")
    p.add_argument("--out-weights-dir", type=Path, default=None, help="Output directory for generated .safetensors and .sha256 files")
    p.add_argument(
        "--out-report-dir",
        type=Path,
        default=Path(__file__).resolve().parent,
        help="Output directory for spectral_audit.json and weights_manifest.json",
    )
    p.add_argument(
        "--ranks",
        type=str,
        default=",".join(str(r) for r in DEFAULT_EXPORT_RANKS),
        help="Comma-separated SVD truncation ranks (default: 1,2,4,8,16)",
    )
    p.add_argument("--no-verify-hashes", action="store_true", help="Skip checking hardcoded donor SHA-256 values")
    p.add_argument("--skip-optional", action="store_true", help="Skip optional c32_hard / c22_hard donors")
    p.add_argument("--skip-export", action="store_true", help="Run spectral audit only without writing weights")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    ranks = [int(x.strip()) for x in args.ranks.split(",") if x.strip()]
    if any(r < 1 or r > 64 for r in ranks):
        raise ValueError(f"Ranks must be in [1, 64], got {ranks}")
    if not args.skip_export and args.out_weights_dir is None:
        raise ValueError("--out-weights-dir is required unless --skip-export is specified")

    donor_dir: Path = args.donor_dir
    out_report_dir: Path = args.out_report_dir
    out_report_dir.mkdir(parents=True, exist_ok=True)

    donors: dict[str, dict[str, np.ndarray]] = {}
    donor_svds: dict[str, dict[str, tuple[np.ndarray, np.ndarray, np.ndarray]]] = {}
    donor_reports: dict[str, Any] = {}
    donor_meta: dict[str, Any] = {}

    for label, (filename, exp_sha) in EXPECTED_DONORS.items():
        path = donor_dir / filename
        if not path.is_file():
            raise FileNotFoundError(f"Required donor missing: {filename}")
        print(f"[load] {label}: {filename}")
        tensors, _, digest = read_safetensors_f32(path)
        if not args.no_verify_hashes and digest != exp_sha:
            raise ValueError(f"{label} SHA-256 mismatch: expected {exp_sha}, got {digest}")
        companion_ok = verify_companion_sha(path, digest)
        validate_c32_schema(tensors, label)
        donors[label] = tensors
        donor_meta[label] = {
            "filename": filename,
            "sha256": digest,
            "expected_sha256_match": (digest == exp_sha),
            "companion_sha256_match": companion_ok,
            "bytes": path.stat().st_size,
            "num_keys": len(tensors),
            "dtype": "F32",
            "role": "primary_kl_donor",
        }
        print(f"[svd ] {label}: 144 matrices in float64...")
        svds, report = compute_donor_svd(tensors)
        donor_svds[label] = svds
        donor_reports[label] = report

    if not args.skip_optional:
        for label, filename in OPTIONAL_DONORS.items():
            path = donor_dir / filename
            if not path.is_file():
                continue
            print(f"[load] {label} (optional): {filename}")
            tensors, _, digest = read_safetensors_f32(path)
            companion_ok = verify_companion_sha(path, digest)
            validate_c32_schema(tensors, label)
            donors[label] = tensors
            donor_meta[label] = {
                "filename": filename,
                "sha256": digest,
                "companion_sha256_match": companion_ok,
                "bytes": path.stat().st_size,
                "num_keys": len(tensors),
                "dtype": "F32",
                "role": "optional_hard_donor",
            }
            print(f"[svd ] {label}: 144 matrices in float64...")
            svds, report = compute_donor_svd(tensors)
            donor_svds[label] = svds
            donor_reports[label] = report

    primary_pairs = [("s4090", "s4091"), ("s4090", "s4092"), ("s4091", "s4092")]
    pairwise: dict[str, Any] = {}
    for a, b in primary_pairs:
        print(f"[pair] {a} vs {b}")
        pairwise[f"{a}_vs_{b}"] = compute_pairwise_comparison(
            a, donors[a], donor_svds[a], b, donors[b], donor_svds[b], include_per_tensor=True
        )
    for opt in OPTIONAL_DONORS:
        if opt in donors:
            print(f"[pair] s4090 vs {opt}")
            pairwise[f"s4090_vs_{opt}"] = compute_pairwise_comparison(
                "s4090",
                donors["s4090"],
                donor_svds["s4090"],
                opt,
                donors[opt],
                donor_svds[opt],
                include_per_tensor=False,
            )

    # Also evaluate 3-seed ensemble spectral summary in memory for audit completeness.
    ensemble_tensors = build_ensemble_3seed(donors)
    print("[svd ] ensemble_3seed: 144 matrices in float64...")
    _, ensemble_report = compute_donor_svd(ensemble_tensors)

    spectral_audit = {
        "schema": {
            "num_keys": EXPECTED_NUM_KEYS,
            "num_gate_matrices": EXPECTED_NUM_GATE_KEYS,
            "core_layers": list(CORE_LAYERS),
            "ports": list(PORTS),
            "projections": list(PROJS),
            "delta_query_key": DELTA_QUERY_KEY,
            "delta_query_shape": list(DELTA_QUERY_SHAPE),
            "dtype": "F32",
            "svd_precision": "float64",
        },
        "donors_location": "$DONOR_DIR",
        "donors": donor_meta,
        "notes": {
            "subspace_overlap_definition": "||basis_a[:, :4]^T @ basis_b[:, :4]||_F^2 / 4",
            "random_baseline_top4_overlap_dim64": 4.0 / 64.0,
            "random_baseline_top4_overlap_dim2304": 4.0 / 2304.0,
            "random_baseline_top4_overlap_dim4608": 4.0 / 4608.0,
            "down_proj_orientation": "down_proj shape [64, 4608]: U in R^64 (bottleneck), V in R^4608 (input)",
            "gate_proj_orientation": "forget/message_gate_proj shape [2304, 64]: U in R^2304 (output), V in R^64 (bottleneck)",
        },
        "spectral_reports": donor_reports,
        "ensemble_3seed_spectral_summary": {
            k: v for k, v in ensemble_report.items() if k != "per_tensor"
        },
        "pairwise_comparisons": pairwise,
    }

    audit_path = out_report_dir / "spectral_audit.json"
    audit_path.write_text(json.dumps(spectral_audit, indent=2) + "\n", encoding="utf-8")
    print(f"[save] {audit_path.name} ({audit_path.stat().st_size} bytes)")

    if args.skip_export:
        return 0

    out_weights_dir: Path = args.out_weights_dir
    out_weights_dir.mkdir(parents=True, exist_ok=True)
    s4090 = donors["s4090"]
    s4090_svds = donor_svds["s4090"]

    variants_manifest: list[dict[str, Any]] = []

    def export(
        filename: str,
        description: str,
        tensors: dict[str, np.ndarray],
        extra: dict[str, Any] | None = None,
    ) -> None:
        validate_c32_schema(tensors, filename)
        out_path = out_weights_dir / filename
        digest, nbytes = write_safetensors_f32(out_path, tensors, metadata=None, write_sha256=True)
        entry = summarize_variant(filename, digest, nbytes, description, tensors, s4090, extra=extra)
        variants_manifest.append(entry)
        print(f"[exp ] {filename} ({nbytes} bytes, sha256={digest[:16]}...)")

    # 1. SVD low-rank truncations of s4090 (144 MessageGate matrices truncated; delta_query kept exact)
    for r in ranks:
        truncated = build_svd_truncation(s4090, s4090_svds, rank=r)
        export(
            f"c32_s4090_svd_r{r}.safetensors",
            f"Rank-{r} exact float64 SVD truncation of all 144 s4090 MessageGate matrices; delta_query kept exact.",
            truncated,
            extra={"rank": r, "delta_query_policy": "exact_s4090"},
        )

    # 2. Component ablations (H2)
    export(
        "c32_s4090_gates_only.safetensors",
        "Component ablation: 144 s4090 MessageGate matrices kept exact; delta_query zeroed.",
        build_gates_only(s4090),
        extra={"kept": ["down_proj", "forget_gate_proj", "message_gate_proj"], "zeroed": ["delta_query"]},
    )
    export(
        "c32_s4090_query_only.safetensors",
        "Component ablation: delta_query kept exact from s4090; all 144 MessageGate matrices zeroed.",
        build_query_only(s4090),
        extra={"kept": ["delta_query"], "zeroed": ["down_proj", "forget_gate_proj", "message_gate_proj"]},
    )
    export(
        "c32_s4090_up_gates_only.safetensors",
        "Component ablation: forget_gate_proj, message_gate_proj, and delta_query kept exact; down_proj zeroed.",
        build_up_gates_only(s4090),
        extra={"kept": ["forget_gate_proj", "message_gate_proj", "delta_query"], "zeroed": ["down_proj"]},
    )

    # 3. 3-seed ensemble
    export(
        "c32_ensemble_3seed.safetensors",
        "Uniform float64 average (s4090 + s4091 + s4092) / 3.0 across all 145 tensors, cast to F32.",
        ensemble_tensors,
        extra={"members": ["s4090", "s4091", "s4092"], "weights": [1 / 3, 1 / 3, 1 / 3]},
    )

    # 4. Norm- & spectrum-preserving negative controls (H2 Shuf falsification)
    perm_layers_tensors, perm_layers_meta = build_perm_layers(s4090, seed=4090)
    export(
        "c32_s4090_perm_layers.safetensors",
        "Negative control: fixed-seed derangement of layers 6..17 across MessageGate and delta_query (norm & spectrum preserved).",
        perm_layers_tensors,
        extra=perm_layers_meta,
    )

    perm_ports_tensors, perm_ports_meta = build_perm_ports(s4090, seed=4091)
    export(
        "c32_s4090_perm_ports.safetensors",
        "Negative control: fixed-seed per-layer derangement of ports (q, k, v, mlp) across MessageGate and delta_query (norm & spectrum preserved).",
        perm_ports_tensors,
        extra=perm_ports_meta,
    )

    rand_ortho_tensors, rand_ortho_meta = build_rand_ortho_matched_svd(s4090, s4090_svds, seed=4092)
    export(
        "c32_s4090_rand_ortho_matched_svd.safetensors",
        "Negative control: Haar-random orthonormal singular vectors with exact s4090 singular value spectrum for all 144 gates and per-layer delta_query.",
        rand_ortho_tensors,
        extra=rand_ortho_meta,
    )

    manifest = {
        "schema_version": 1,
        "donors_location": "$DONOR_DIR",
        "weights_location": "$OUT_WEIGHTS_DIR",
        "source_donors": {
            k: {
                "filename": v["filename"],
                "sha256": v["sha256"],
                "bytes": v["bytes"],
                "role": v["role"],
            }
            for k, v in donor_meta.items()
        },
        "variants_count": len(variants_manifest),
        "variants": variants_manifest,
    }
    manifest_path = out_report_dir / "weights_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"[save] {manifest_path.name} ({manifest_path.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

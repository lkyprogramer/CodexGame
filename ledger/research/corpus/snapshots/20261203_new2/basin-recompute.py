"""Recompute BasinKV's published ratios and the llama.cpp allocation estimate."""
import json
import math
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REPO = ROOT / "repos" / "zellige-ai__basinkv"
LOG = (REPO / "docs/summaries/benchmark-track-a-oasiskv.md").read_text()
MIB = 2**20


def strings(pattern, line):
    match = re.search(pattern, line)
    if not match:
        raise ValueError(f"Missing inputs in: {line}")
    return match.groups()


def l4_footprint(depth, mask_heads=1):
    # llama-bench sets n_ctx = depth + 128 generated tokens. Match the
    # reported 256-token rounding and the pool's 2,048-token minimum.
    context = max(2048, math.ceil((depth + 128) / 256) * 256)
    layers, h_q, h_kv, dim = 10, 16, 2, 256
    block, blocks_hot, blocks_cold, cap = 16, 128, context // 16, 64
    sparse = blocks_hot - 4 - 12
    hot = layers * 2 * h_kv * blocks_hot * block * dim * 2
    index = layers * h_kv * blocks_cold * (dim // 2 + 8)
    layer_meta = (
        4 + 8 + h_kv * blocks_hot * 4 + h_kv * blocks_cold * 4
        + h_kv * blocks_hot * 8 + 2 * h_kv * cap * 4 + h_kv * cap
        + h_kv * sparse * 4 + 8 + h_q * dim * 4 + mask_heads * blocks_hot * block * 2
    )
    metadata = layers * layer_meta + h_kv * blocks_cold * 4 + dim * 4
    host = layers * 2 * h_kv * context * (dim // 2 + 4)
    return {
        "allocated_tokens": context,
        "hot_MiB": hot / MIB,
        "index_MiB": index / MIB,
        "metadata_MiB": metadata / MIB,
        "gpu_subtotal_MiB": (hot + index + metadata) / MIB,
        "host_estimate_MiB": host / MIB,
    }


def compare_rates(base, quest, sphere):
    return {
        "stock_tps": base,
        "quest_tps": quest,
        "sphere_tps": sphere,
        "quest_change_pct": (quest / base - 1) * 100,
        "sphere_change_pct": (sphere / base - 1) * 100,
    }


def main():
    l4 = LOG.split("#### B. Real 24 GB GPU Verification")[1].split("#### C.")[0]
    rows = []
    for line in l4.splitlines():
        if not line.startswith("| `d = "):
            continue
        depth, tps, spread, gpu, host = strings(
            r'^\| `d = ([\d,]+)`[^|]*\|[^|]+\|[^`|]*`([\d.]+) ± ([\d.]+)`[^|]*\|'
            r' `([\d.]+) MiB` / `([\d,.]+) MiB`', line,
        )
        depth = int(depth.replace(",", ""))
        result = l4_footprint(depth)
        per_head_gpu = l4_footprint(depth, mask_heads=16)["gpu_subtotal_MiB"]
        assert math.isclose(per_head_gpu, float(gpu), abs_tol=0.005)
        assert math.isclose(result["host_estimate_MiB"], float(host.replace(",", "")), abs_tol=0.005)
        rows.append({
            "depth": depth, "tps": float(tps), "reported_spread": float(spread),
            "reported_gpu_MiB": float(gpu), "initial_per_head_mask_MiB": per_head_gpu, **result,
        })
    assert len(rows) == 4

    inkling = LOG.split("### 8.22 ")[1].split("### 8.23 ")[0]
    inkling_rows = {}
    for line in inkling.splitlines():
        if not line.startswith("| **`Inkling 2 Mini`**") or "Run " not in line:
            continue
        depth = int(strings(r'`d = ([\d,]+)`', line)[0].replace(",", ""))
        rates = [float(x) for x in re.findall(r'`([\d.]+) t/s`', line)]
        inkling_rows[depth] = compare_rates(*rates)
    assert len(inkling_rows) == 4
    passkey_rates = []
    for line in inkling.splitlines():
        if not line.startswith("| **`Inkling 2 Mini`**") or "35,084" not in line:
            continue
        p, d = strings(r'`([\d,.]+) t/s` / `([\d.]+) t/s`', line)
        passkey_rates.append((float(p.replace(",", "")), float(d)))
    assert len(passkey_rates) == 3

    n, h, d, w = 262144, 16 * 4, 256, 2048
    print(json.dumps({
        "L4": {
            "bench_rows": rows,
            "synthetic_deep_over_own_zero_pct": rows[-1]["tps"] / rows[0]["tps"] * 100,
            "synthetic_zero_over_stock_zero_pct": rows[0]["tps"] / 71.22 * 100,
            "synthetic_stock_div_basin_estimate_256K": 5125 / rows[-1]["reported_gpu_MiB"],
            "live_peak_GiB": 21885 / 1024,
            "live_total_minus_peak_MiB": 23034 - 21885,
            "live_ecc_usable_minus_peak_MiB_arithmetic": 22614.19 - 21885,
            "unmeasured_stock_global_KV_payload_MiB_q8_0": {x: 20 * x * 1024 * 34 / 64 / 1024 for x in (64, 128, 256)},
            "unmeasured_stock_global_KV_payload_MiB_q4_0": {x: 20 * x * 1024 * 18 / 64 / 1024 for x in (64, 128, 256)},
        },
        "inkling": {
            "bench_depths": inkling_rows,
            "passkey_decode": compare_rates(*(decode for _, decode in passkey_rates)),
            "passkey_prefill": compare_rates(*(prefill for prefill, _ in passkey_rates)),
        },
        "qwen27b_formula_only": {
            "f16_GiB": n * h * 4 * d / 2**30,
            "ideal_int4_GiB": n * h * d / 2**30,
            "quest_hot_plus_index_MiB": (w * h * 4 * d + n // 16 * h * (2 * d + 8)) / MIB,
            "sphere_hot_plus_index_MiB": (w * h * 4 * d + n // 16 * h * (d // 2 + 8)) / MIB,
            "int8_host_GiB": n * h * 2 * (d + 4) / 2**30,
            "wht_int4_host_GiB": n * h * 2 * (d // 2 + 4) / 2**30,
        },
    }, indent=2))


if __name__ == "__main__":
    main()

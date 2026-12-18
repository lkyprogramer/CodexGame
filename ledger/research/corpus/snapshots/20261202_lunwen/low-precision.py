#!/usr/bin/env python3
"""Recompute synthetic low-precision examples. CPU, standard library, exact arithmetic."""
import json
from fractions import Fraction as Q


def positive_e4m3():
    values = []
    for code in range(127):
        exponent, mantissa = divmod(code, 8)
        value = Q(mantissa, 512) if exponent == 0 else (1 + Q(mantissa, 8)) * Q(2) ** (exponent - 7)
        values.append(value)
    return tuple(values)


E4M3 = positive_e4m3()
E2M1 = (0, Q(1, 2), 1, Q(3, 2), 2, 3, 4, 6)


def quantize(value, codebook):
    magnitude = abs(value)
    code = min(range(len(codebook)), key=lambda i: (abs(magnitude - codebook[i]), i % 2))
    return codebook[code] if value >= 0 else -codebook[code]


def encode_block(values, target, tensor_scale=Q(1)):
    scale = quantize(max(map(abs, values)) / (tensor_scale * target), E4M3)
    codes = [quantize(Q(v) / (tensor_scale * scale), E2M1) if scale else 0 for v in values]
    restored = [tensor_scale * scale * c for c in codes]
    return restored, scale


def mse(values, restored):
    return Q(sum((a - b) ** 2 for a, b in zip(values, restored, strict=True)), len(values))


def compute():
    cases = []
    for values in ((10, 20, 30, 40), (15, 30, 120, 180)):
        restored4, scale4 = encode_block(values, 4)
        restored6, scale6 = encode_block(values, 6)
        cases.append({
            "input": list(values),
            "scale_M4_M6": [scale4, scale6],
            "restored_M4": restored4,
            "restored_M6": restored6,
            "mse_M4_M6": [mse(values, restored4), mse(values, restored6)],
            "winner": 4 if mse(values, restored4) < mse(values, restored6) else 6,
        })

    anchor = (1,) * 16
    alpha_first = Q(1, 6 * 256)
    alpha_after = Q(8, 6 * 256)
    first, old_block_scale = encode_block(anchor, 6, alpha_first)
    new_with_frozen, _ = encode_block((8,) * 16, 6, alpha_first)

    values = (6, 5, 1) + (0,) * 13
    restored4, _ = encode_block(values, 4)
    restored6, _ = encode_block(values, 6)
    probe_coordinate = 2
    assert mse(values, restored4) < mse(values, restored6)
    assert abs(values[probe_coordinate] - restored4[probe_coordinate]) > abs(values[probe_coordinate] - restored6[probe_coordinate])
    assert [case["winner"] for case in cases] == [4, 6]
    assert cases[1]["mse_M4_M6"] == [Q(273, 4), 0]
    assert first[0] == 1 and old_block_scale == 256 and new_with_frozen[0] == Q(7, 4)
    assert E4M3[-1] == 448 and quantize(Q(5), E2M1) == 4

    recurrence = []
    for gain in (Q(1, 2), Q(1), Q(3, 2)):
        delta = Q(0)
        trace = []
        for _ in range(3):
            delta = gain * delta + Q(1, 100)
            trace.append(delta)
        recurrence.append({"gain": gain, "absolute_error_after_each_pass": trace})
    assert [r["absolute_error_after_each_pass"][-1] for r in recurrence] == [Q(7, 400), Q(3, 100), Q(19, 400)]

    shape = 128
    heads = 8
    visits = 8
    global_fp16 = 2 * shape * heads * 2 * visits
    global_kv8 = 2 * (shape + 4) * heads * visits
    ring_rows = 3072
    ring_bytes = 2 * shape * heads * 2 * 40 * ring_rows
    bytes_by_capacity = []
    for capacity in (65536, 130944, 131072, 132096, 204800, 205824):
        bytes_by_capacity.append({
            "capacity": capacity,
            "all_f16_counterfactual_MiB": Q(capacity * global_fp16 + ring_bytes, 2**20),
            "global_kv8_plus_swa_f16_MiB": Q(capacity * global_kv8 + ring_bytes, 2**20),
            "saving_MiB": Q(capacity * (global_fp16 - global_kv8), 2**20),
        })
    return {
        "method": "All arithmetic is exact over rationals. RNE uses code parity on midpoint. Codebook lookup saturates at the largest finite value. No GPU, model, binary32 roundoff, latency or accuracy is measured.",
        "paper_table2": cases,
        "dynamic_scale_counterexample": {
            "per_token_block": 16,
            "first_token_all_values": 1,
            "second_token_all_values": 8,
            "initial_alpha": alpha_first,
            "grown_alpha": alpha_after,
            "first_before_scale_update": first[0],
            "first_if_reinterpreted_after_update": first[0] * alpha_after / alpha_first,
            "second_if_old_alpha_frozen": new_with_frozen[0],
            "second_with_row_local_alpha": encode_block((8,) * 16, 6, alpha_after)[0][0],
            "row_local_scale_bytes_per_128_element_head_K_or_V": 4,
            "implication": "A new tensor-wide scale cannot reinterpret older bytes. Fixed scale can saturate; row-local scales or explicit immutable scope have storage, traffic and lifecycle costs."
        },
        "equal_byte_objective_counterexample": {
            "16_inputs": values,
            "bytes_both": "8 packed bytes + 1 block scale byte + same amortized tensor scale",
            "mse_M4_M6": [mse(values, restored4), mse(values, restored6)],
            "input_selected_by_unit_probe": values[probe_coordinate],
            "selected_coordinate_reconstructed_M4_M6": [restored4[probe_coordinate], restored6[probe_coordinate]],
            "implication": "Adaptive MSE wins on the block, yet a unit query (K) or an isolated read of this coordinate (V) gives a strictly worse result."
        },
        "loop_error": {"local_error": Q(1, 100), "three_passes": recurrence, "router_example": "Reference kth-to-next gap 0.001, per-logit error <= 0.0015: lower the kth logit and raise the next, reversing the order. A sufficient deterministic no-flip margin for a uniform epsilon bound is gap > 2*epsilon."},
        "cache_bytes": {
            "global_f16_bytes_per_position_eight_visits": global_fp16,
            "global_kv8_bytes_per_position_eight_visits": global_kv8,
            "global_only_compression": Q(global_fp16, global_kv8),
            "swa_ring_rows_each_at_tmax_2048": ring_rows,
            "swa_ring_40_visits_MiB": Q(ring_bytes, 2**20),
            "combined_KV_excluding_draft_workspace_weights_and_runtime": bytes_by_capacity,
            "equal_FP8_bytes_per_128_values": {
                "E4M3_with_one_FP32_scale": 128 + 4,
                "E4M3_with_two_FP16_scales": 128 + 2 * 2,
            },
            "per_128_values_at_integral_blocks_K_or_V": {
                "MXFP4_32_one_UE8M0_per_block": 64 + 4,
                "NVFP4_16_one_E4M3_per_block": 64 + 8,
                "INT4_group32_one_FP16_symmetric_scale_no_zero_point": 64 + 4 * 2,
                "packed_FP6_group32_one_FP16_scale": 96 + 4 * 2,
            }
        },
    }


def encode_json(value):
    if isinstance(value, Q):
        return {"fraction": str(value), "decimal": float(value)}
    raise TypeError(type(value))


if __name__ == "__main__":
    print(json.dumps(compute(), indent=2, default=encode_json, ensure_ascii=False))

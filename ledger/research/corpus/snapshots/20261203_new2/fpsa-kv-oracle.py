"""Recompute the illustrative FPSA cache cost and a causal equivalence check."""
import json
import math

inputs = (-1.2, 0.4, 1.1, -0.6)
iterations = 4
damping = 0.8
tolerance = 0.025
values = tuple(0.65 * x for x in inputs)


def update(z, keys, visible_values):
    scores = [0.9 * z * key for key in keys]
    weights = [math.exp(score - max(scores)) for score in scores]
    attention = 0.9 * sum(w * v for w, v in zip(weights, visible_values)) / sum(weights)
    return (1.0 - damping) * z + damping * attention


# Synchronous prefill using a deterministic token-local first-crossing freeze.
full = [inputs]
frozen = [False] * len(inputs)
for _ in range(iterations):
    state = full[-1]
    next_state = []
    for pos, z in enumerate(state):
        candidate = update(z, state[:pos + 1], values[:pos + 1])
        next_state.append(z if frozen[pos] else candidate)
        frozen[pos] |= abs(candidate - z) / max(abs(z), 1e-8) < tolerance
    full.append(tuple(next_state))


def decode(cache_style):
    histories = []
    for pos, z in enumerate(inputs):
        track = [z]
        frozen = False
        for step in range(iterations):
            keys = [history[step if cache_style == "trajectory" else -1] for history in histories]
            candidate = update(z, keys + [z], values[:pos + 1])
            if not frozen:
                frozen = abs(candidate - z) / max(abs(z), 1e-8) < tolerance
                z = candidate
            track.append(z)
        histories.append(track)
    return [tuple(track[step] for track in histories) for step in range(iterations + 1)]


same_round = decode("trajectory")
final_only = decode("final")
exact_error = max(abs(a - b) for row, reference in zip(same_round, full) for a, b in zip(row, reference))
approx_error = max(abs(a - b) for a, b in zip(final_only[-1], full[-1]))
assert exact_error < 1e-12
assert approx_error > 1e-3

# A1/R3: 200 Ki input + 1024 output. kv_rows uses the SWA window plus prefill TMAX.
capacity = 205824
kv_heads, head_size = 8, 128
swa_window, prefill_tmax = 1024, 2048
swa_rows = swa_window + prefill_tmax
global_slots, window_slots = 8, 40
gib = 1024**3
global_k = capacity * (kv_heads * head_size + kv_heads * 4)
window_k = swa_rows * kv_heads * head_size * 2
baseline = 2 * (global_slots * global_k + window_slots * window_k)
result = {
    "scope": "CPU scalar single-head causal synthetic reference; zero model/GPU measurements",
    "causal_test": {
        "iterations": iterations,
        "freeze_tolerance": tolerance,
        "full_final": full[-1],
        "same_round_max_abs_all_steps": exact_error,
        "final_k_only_final": final_only[-1],
        "final_k_only_max_abs_final": approx_error,
    },
    "cache_ledger": {
        "global_rows": capacity,
        "allocated_rows_per_swa_ring": swa_rows,
        "global_k_one_slot_gib": global_k / gib,
        "window_k_one_slot_gib": window_k / gib,
        "baseline_gib": baseline / gib,
        "unique_k_trajectories": iterations,
        "extra_gib_for_1_global_slot": (iterations - 1) * global_k / gib,
        "extra_gib_for_2_global_slots": (iterations - 1) * 2 * global_k / gib,
        "extra_gib_for_all_global_slots": (iterations - 1) * global_slots * global_k / gib,
        "all_slots_total_gib": (iterations + 1) * baseline / 2 / gib,
    },
    "algebra_checks": {
        "table_2_flop_ratio": 56 / 37,
        "table_1_p50_ratio": 19.3 / 14.2,
        "table_1_p99_ratio": 31.5 / 15.0,
        "table_1_throughput_ratio": 128 / 344,
        "mistral_standard_qkvo_lora_trainable_r16": 32 * 16 * (2 * (4096 + 4096) + 2 * (4096 + 1024)),
        "damping_upper_bound_f_positive_half_alpha_point_eight": 0.2 + 0.8 * 0.5,
        "damping_exact_rate_f_negative_half_alpha_point_eight": abs(0.2 - 0.8 * 0.5),
    },
}
print(json.dumps(result, indent=2))

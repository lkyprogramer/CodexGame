# `mt_probe_v1` — Multi-Token Autoregressive & Counterfactual Depth-Probe Benchmark

Pure Python standard-library benchmark suite and offline sandboxed scorer targeting **multi-token autoregressive KV / `shortconv` exposure bias** and **genuine combinatorial cross-pass computation** (no mental mod-97 arithmetic). Compatible with Python 3.11+ (`python3.11` and `python3`).

## Files

| File | Role |
| --- | --- |
| `make_mt_probe.py` | Deterministic generator for `mt_dev.jsonl`, `mt_pilot.jsonl`, and `mt_data.sha256` |
| `score_mt_probe.py` | Offline sandboxed verifier, exposure-bias diagnostics, and paired statistical engine |
| `test_mt_probe.py` | `unittest` verification suite (reproducibility, 100% ref pass, 0% cross-swap, disjointness, edge cases) |
| `mt_dev.jsonl` | 24 worlds x 2 (`orig`, `cf`) = 48 prompts (8 worlds/domain, `seed=20261225`) |
| `mt_pilot.jsonl` | 48 worlds x 2 (`orig`, `cf`) = 96 prompts (16 worlds/domain, `seed=20261226`) |
| `mt_data.sha256` | Frozen SHA-256 digests for both JSONL splits |

### Frozen Checksums (`mt_data.sha256`)

- `mt_dev.jsonl`: `46bb3bd8ff3175ef4bb47e2446e9797a1e92fde89385280a1e36a702f96d1989`
- `mt_pilot.jsonl`: `e9147f7690d61593b932911e9e9622a7579349863a588cbd636f94d3dc2ec577`

## Domains & Counterfactual Design

Every world consists of a paired `(orig, cf)` prompt sharing the same world skeleton with a minimal causal perturbation that deterministically changes the required multi-token output (`0%` cross-satisfaction between `orig` and `cf` references).

1. **`json_transform`** (`max_new_tokens=256`):
   - 7–10 JSON records with 4 attributes (`id`, group/zone, enabled/tier, integer `score` in `6..29`) plus a 2-condition filter and sort rule.
   - Output: single-line `{"ids": [...], "count": K, "sum": S, "max_id": "..."}` with `2 <= K <= 4`, `S < 100`, and unique maximum score.
   - Counterfactual: flips a single predicate/group/tier/bound/parity condition so **all four fields** (`ids`, `count`, `sum`, `max_id`) change.
   - Diagnostics: early-vs-late field accuracy (`ids_0_exact`, `ids_exact`, `count_exact`, `sum_exact`, `max_id_exact`, `early_minus_late_ids0_minus_maxid`).

2. **`graph_path`** (`max_new_tokens=256`):
   - 16–24 shuffled directed edges forming a DAG with 3–4 terminal sinks (out-degree 0) and a **provably unique** path of 4, 5, or 6 hops from `start` to a sink, plus integer node tags (`1..9`).
   - Output: single-line `{"path": [...], "hops": K, "terminal_tag": T}`.
   - Counterfactual: rewires hop `1` or `2` onto a distractor branch leading to a different terminal sink, changing sink node, `terminal_tag`, and `hops`.
   - Diagnostics: `start_exact`, `first_hop_exact`, `mean_prefix_valid_hops`, `mean_expected_hops`, `path_exact`, `hops_exact`, `terminal_tag_exact`.

3. **`code_patch`** (`max_new_tokens=384`):
   - 24 distinct pure-Python algorithmic micro-tasks: 8 exclusively in `dev`, 16 exclusively in `pilot` (100% disjoint families and function names).
   - Every task provides a buggy starter function (verified `0/48` accidental passes against hidden tests) and a precise spec; `cf` shifts a key specification boundary/mode.
   - Oracle: strips optional `<think>...</think>`, extracts raw/fenced Python code, enforces AST safety (allowlist of pure stdlib modules; blocks `os`/`sys`/`subprocess`/`socket`/`open`/`eval`/`exec`/`__import__` and dunder attributes), and runs 6 hidden assertions with strict type+value equality inside `subprocess.run([sys.executable, "-I", "-B", ...], timeout=2.0)` with clean temp cwd and minimal env.

### Dev vs. Pilot Disjointness

- Disjoint `template_id` sets across all 3 domains.
- `json_transform`: disjoint IDs, ID prefixes, non-numeric attribute names (`group`/`enabled` vs `zone`/`tier`), and categorical values (`alpha..delta` vs `north..core`, `gold/silver/bronze`).
- `graph_path`: disjoint node names, node prefixes (`A..H` vs `J..LB`), and edge presentation formats (`u -> v` vs JSON `[u, v]`).
- `code_patch`: 8 disjoint `dev` families (`rle_compress`, `balanced_brackets`, `interval_union`, `bounded_fifo_cache`, `sparse_dot_product`, `monotonic_next_greater`, `version_compare`, `two_pointer_subarray`) vs 16 disjoint `pilot` families (`sliding_window_max`, `rle_decompress`, `topo_degree_check`, `prefix_histogram_query`, `ring_buffer_slice`, `csv_quoted_split`, `base_k_encode`, `stable_dedup`, `protocol_fsm_validator`, `matrix_spiral_ring`, `roman_to_int`, `event_rate_limiter`, `diff_consecutive_peaks`, `chunk_with_pad`, `weighted_moving_avg`, `dict_deep_diff_keys`).

## Record Schema

Each JSONL line includes: `case_id`, `world_id`, `split`, `variant` (`"orig" | "cf"`), `domain`, `template_id`, `prompt_completion`, `prompt_chat`, `reference_output`, `oracle_spec`, `max_new_tokens`, `cf_note`.

## Outcome Taxonomy

Every prediction is classified into exactly one mutually exclusive outcome:

`PASS`, `WRONG_VALUE`, `INVALID_TRAJECTORY`, `TEST_FAIL`, `PARSE_OR_SYNTAX_ERROR`, `TRUNCATED_IN_THINK`, `TRUNCATED_OUTPUT`, `TIMEOUT`, `UNSAFE_CODE`.

## Paired Statistical Gates

With `--baseline`, `score_mt_probe.py` computes (candidate minus baseline):

- World-clustered **stratified** paired bootstrap 95% CI (`B=10000`, `seed=4090`, resampling worlds with replacement within each domain).
- World-level `both_correct` contingency table (`both_pass`, `repaired`, `broken`, `both_fail`) and exact two-sided McNemar `p`-value.
- Predeclared gates (reported for `macro_task_success` and `world_both_correct`):
  - `H1_superiority`: `ci95_low > 0.0 and delta >= +0.03`
  - `H3_r3_non_inferiority`: `ci95_low > -0.03`

## Usage

```bash
# Regenerate frozen datasets and checksums
python3.11 make_mt_probe.py

# Run verification suite (works with python3.11 and python3)
python3.11 -B -m unittest -v test_mt_probe.py

# Score predictions (optionally paired against baseline)
python3.11 -B score_mt_probe.py \
  --dataset mt_pilot.jsonl \
  --predictions cand_preds.jsonl \
  --baseline base_preds.jsonl \
  --out report.json
```

Prediction JSONL records require `case_id` and one of `response`, `prediction`, `output`, `text`, or `completion` (optional `finish_reason`, e.g. `"stop"` or `"length"`).

## Verification Status

- `mt_dev.jsonl`: 48/48 reference `PASS`, 0/48 cross-swapped `PASS`, 24/24 worlds `both_correct`.
- `mt_pilot.jsonl`: 96/96 reference `PASS`, 0/96 cross-swapped `PASS`, 48/48 worlds `both_correct`.
- `code_patch` starter code leaks: 0/48 passing either `orig` or `cf`.
- `test_mt_probe.py`: 17/17 tests passed on both Python 3.11.7 and Python 3.14.6.

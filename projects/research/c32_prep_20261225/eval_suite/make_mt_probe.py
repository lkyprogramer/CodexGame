#!/usr/bin/env python3
"""Deterministic generator for the mt_probe_v1 benchmark.

Generates:
  - mt_dev.jsonl   (24 worlds x 2 variants = 48 prompts; 8 worlds/domain, seed=20261225)
  - mt_pilot.jsonl (48 worlds x 2 variants = 96 prompts; 16 worlds/domain, seed=20261226)
  - mt_data.sha256 (SHA-256 checksums for both frozen JSONL files)

Pure Python standard library; compatible with Python 3.11+.
"""

from __future__ import annotations

import hashlib
import json
import random
from pathlib import Path
from typing import Any, Callable

BENCHMARK_VERSION = "mt_probe_v1"
DEV_SEED = 20261225
PILOT_SEED = 20261226

# ---------------------------------------------------------------------------
# Strictly disjoint identifier pools between dev and pilot
# ---------------------------------------------------------------------------

DEV_JT_PREFIXES = ["ax", "br", "cl", "dk", "ev", "fn", "gr", "hx"]
DEV_JT_GROUPS = ["alpha", "beta", "gamma", "delta"]
DEV_JT_FIELD_MAP = {"group": "group", "flag": "enabled", "score": "score"}

PILOT_JT_PREFIXES = [
    "kp", "lm", "mq", "nv", "pr", "qt", "rw", "sv",
    "tz", "uk", "vn", "wx", "yc", "zb", "jd", "hg",
]
PILOT_JT_ZONES = ["north", "south", "east", "west", "core"]
PILOT_JT_TIERS = ["gold", "silver", "bronze"]
PILOT_JT_FIELD_MAP = {"group": "zone", "flag": "tier", "score": "score"}

DEV_GP_PREFIXES = ["A", "B", "C", "D", "E", "F", "G", "H"]
PILOT_GP_PREFIXES = [
    "J", "K", "M", "N", "P", "Q", "R", "S",
    "T", "U", "W", "X", "Y", "Z", "LA", "LB",
]


# ---------------------------------------------------------------------------
# Typed test-value encoding for JSON-safe tuple/dict/primitive serialization
# ---------------------------------------------------------------------------

def encode_val(value: Any) -> Any:
    """Encode Python values losslessly to JSON, preserving tuples."""
    if isinstance(value, tuple):
        return {"__tuple__": [encode_val(v) for v in value]}
    if isinstance(value, list):
        return [encode_val(v) for v in value]
    if isinstance(value, dict):
        return {k: encode_val(v) for k, v in value.items()}
    return value


def decode_val(value: Any) -> Any:
    """Inverse of encode_val."""
    if isinstance(value, list):
        return [decode_val(v) for v in value]
    if isinstance(value, dict):
        if len(value) == 1 and "__tuple__" in value:
            return tuple(decode_val(v) for v in value["__tuple__"])
        return {k: decode_val(v) for k, v in value.items()}
    return value


# ---------------------------------------------------------------------------
# Domain 1: json_transform
# ---------------------------------------------------------------------------

def _eval_jt(
    records: list[dict[str, Any]],
    predicate: Callable[[dict[str, Any]], bool],
    sort_key: Callable[[dict[str, Any]], Any],
) -> dict[str, Any] | None:
    matched = [r for r in records if predicate(r)]
    if not (2 <= len(matched) <= 4):
        return None
    total = sum(int(r["score"]) for r in matched)
    if total >= 100:
        return None
    ordered = sorted(matched, key=sort_key)
    max_score = max(int(r["score"]) for r in matched)
    max_candidates = [r for r in matched if int(r["score"]) == max_score]
    if len(max_candidates) != 1:
        return None
    return {
        "ids": [r["id"] for r in ordered],
        "count": len(ordered),
        "sum": total,
        "max_id": max_candidates[0]["id"],
    }


def _jt_outputs_strongly_distinct(a: dict[str, Any], b: dict[str, Any]) -> bool:
    return (
        a["ids"] != b["ids"]
        and a["count"] != b["count"]
        and a["sum"] != b["sum"]
        and a["max_id"] != b["max_id"]
    )


def _format_jt_prompts(
    records: list[dict[str, Any]],
    rule_text: str,
    sort_text: str,
) -> tuple[str, str]:
    rec_lines = "\n".join(json.dumps(r, separators=(",", ":")) for r in records)
    spec = (
        "Filter the JSON records below and return a single-line JSON object with exact keys "
        '{"ids": [...], "count": K, "sum": S, "max_id": "..."}.\n'
        "- ids: matching record ids ordered by the sort rule.\n"
        "- count: number of matching records.\n"
        "- sum: sum of score across matching records.\n"
        "- max_id: id of the matching record with the highest score.\n\n"
        f"Filter rule: {rule_text}\n"
        f"Sort rule: {sort_text}\n\n"
        f"Records:\n{rec_lines}\n"
    )
    prompt_completion = spec + "\nOutput:\n"
    prompt_chat = (
        spec
        + "\nRespond with ONLY the single-line JSON object, with no extra commentary."
    )
    return prompt_completion, prompt_chat


def _build_dev_jt_world(idx: int, rng: random.Random) -> list[dict[str, Any]]:
    prefix = DEV_JT_PREFIXES[idx]
    world_id = f"dev_json_transform_{idx + 1:02d}"
    template_cycle = [
        "dev_jt_enabled_score_gt_asc",
        "dev_jt_group_score_ge_desc",
        "dev_jt_disabled_group_neq_id_asc",
        "dev_jt_group_score_le_asc",
    ]
    template_id = template_cycle[idx % len(template_cycle)]

    for _attempt in range(500):
        n_records = rng.randint(7, 10)
        nums = sorted(rng.sample(range(11, 90), n_records))
        groups = [rng.choice(DEV_JT_GROUPS) for _ in range(n_records)]
        flags = [rng.choice([True, False]) for _ in range(n_records)]
        scores = rng.sample(range(6, 30), n_records)
        records = [
            {
                "id": f"{prefix}{nums[i]}",
                "group": groups[i],
                "enabled": flags[i],
                "score": scores[i],
            }
            for i in range(n_records)
        ]

        if template_id == "dev_jt_enabled_score_gt_asc":
            thr = rng.randint(12, 20)
            orig_pred = lambda r, t=thr: r["enabled"] is True and r["score"] > t
            cf_pred = lambda r, t=thr: r["enabled"] is False and r["score"] > t
            sort_key = lambda r: (r["score"], r["id"])
            orig_rule = f"enabled is true and score > {thr}"
            cf_rule = f"enabled is false and score > {thr}"
            sort_text = "score ascending, then id ascending"
            cf_note = "Flipped enabled predicate from true to false."
        elif template_id == "dev_jt_group_score_ge_desc":
            g1, g2 = rng.sample(DEV_JT_GROUPS, 2)
            thr = rng.randint(10, 18)
            orig_pred = lambda r, g=g1, t=thr: r["group"] == g and r["score"] >= t
            cf_pred = lambda r, g=g2, t=thr: r["group"] == g and r["score"] >= t
            sort_key = lambda r: (-r["score"], r["id"])
            orig_rule = f'group == "{g1}" and score >= {thr}'
            cf_rule = f'group == "{g2}" and score >= {thr}'
            sort_text = "score descending, then id ascending"
            cf_note = f"Switched target group from {g1} to {g2}."
        elif template_id == "dev_jt_disabled_group_neq_id_asc":
            g_excl = rng.choice(DEV_JT_GROUPS)
            orig_pred = lambda r, g=g_excl: r["enabled"] is False and r["group"] != g
            cf_pred = lambda r, g=g_excl: r["enabled"] is True and r["group"] != g
            sort_key = lambda r: r["id"]
            orig_rule = f'enabled is false and group != "{g_excl}"'
            cf_rule = f'enabled is true and group != "{g_excl}"'
            sort_text = "id ascending"
            cf_note = "Flipped enabled predicate from false to true."
        else:
            g_target = rng.choice(DEV_JT_GROUPS)
            thr_a, thr_b = 18, 28
            orig_pred = lambda r, g=g_target: r["group"] == g and r["score"] <= thr_a
            cf_pred = lambda r, g=g_target: r["group"] == g and r["score"] <= thr_b
            sort_key = lambda r: (r["score"], r["id"])
            orig_rule = f'group == "{g_target}" and score <= {thr_a}'
            cf_rule = f'group == "{g_target}" and score <= {thr_b}'
            sort_text = "score ascending, then id ascending"
            cf_note = f"Raised score upper bound from {thr_a} to {thr_b}."

        orig_ans = _eval_jt(records, orig_pred, sort_key)
        cf_ans = _eval_jt(records, cf_pred, sort_key)
        if orig_ans and cf_ans and _jt_outputs_strongly_distinct(orig_ans, cf_ans):
            out = []
            for variant, rule, ans in [
                ("orig", orig_rule, orig_ans),
                ("cf", cf_rule, cf_ans),
            ]:
                pc, pch = _format_jt_prompts(records, rule, sort_text)
                out.append(
                    {
                        "case_id": f"{world_id}_{variant}",
                        "world_id": world_id,
                        "split": "dev",
                        "variant": variant,
                        "domain": "json_transform",
                        "template_id": template_id,
                        "prompt_completion": pc,
                        "prompt_chat": pch,
                        "reference_output": json.dumps(ans, separators=(", ", ": ")),
                        "oracle_spec": {
                            "expected": ans,
                            "record_count": len(records),
                            "rule": rule,
                            "sort": sort_text,
                        },
                        "max_new_tokens": 256,
                        "cf_note": cf_note,
                    }
                )
            return out
    raise RuntimeError(f"Failed to generate dev json_transform world {world_id}")


def _build_pilot_jt_world(idx: int, rng: random.Random) -> list[dict[str, Any]]:
    prefix = PILOT_JT_PREFIXES[idx]
    world_id = f"pilot_json_transform_{idx + 1:02d}"
    template_cycle = [
        "pilot_jt_tier_score_between_asc",
        "pilot_jt_zone_not_tier_desc",
        "pilot_jt_zoneset_score_gt_id_desc",
        "pilot_jt_tierset_score_parity_asc",
    ]
    template_id = template_cycle[idx % len(template_cycle)]

    for _attempt in range(800):
        n_records = rng.randint(7, 10)
        nums = sorted(rng.sample(range(12, 95), n_records))
        zones = [rng.choice(PILOT_JT_ZONES) for _ in range(n_records)]
        tiers = [rng.choice(PILOT_JT_TIERS) for _ in range(n_records)]
        scores = rng.sample(range(6, 30), n_records)
        records = [
            {
                "id": f"{prefix}{nums[i]}",
                "zone": zones[i],
                "tier": tiers[i],
                "score": scores[i],
            }
            for i in range(n_records)
        ]

        if template_id == "pilot_jt_tier_score_between_asc":
            t1, t2 = rng.sample(PILOT_JT_TIERS, 2)
            lo = rng.randint(8, 13)
            hi = rng.randint(22, 29)
            orig_pred = lambda r, t=t1, l=lo, h=hi: r["tier"] == t and l <= r["score"] <= h
            cf_pred = lambda r, t=t2, l=lo, h=hi: r["tier"] == t and l <= r["score"] <= h
            sort_key = lambda r: (r["score"], r["id"])
            orig_rule = f'tier == "{t1}" and {lo} <= score <= {hi}'
            cf_rule = f'tier == "{t2}" and {lo} <= score <= {hi}'
            sort_text = "score ascending, then id ascending"
            cf_note = f"Switched tier filter from {t1} to {t2}."
        elif template_id == "pilot_jt_zone_not_tier_desc":
            z1, z2 = rng.sample(PILOT_JT_ZONES, 2)
            excl = rng.choice(PILOT_JT_TIERS)
            orig_pred = lambda r, z=z1, e=excl: r["zone"] == z and r["tier"] != e
            cf_pred = lambda r, z=z2, e=excl: r["zone"] == z and r["tier"] != e
            sort_key = lambda r: (-r["score"], r["id"])
            orig_rule = f'zone == "{z1}" and tier != "{excl}"'
            cf_rule = f'zone == "{z2}" and tier != "{excl}"'
            sort_text = "score descending, then id ascending"
            cf_note = f"Switched zone filter from {z1} to {z2}."
        elif template_id == "pilot_jt_zoneset_score_gt_id_desc":
            z1, z2, z3 = rng.sample(PILOT_JT_ZONES, 3)
            thr = rng.randint(12, 19)
            orig_set = {z1, z2}
            cf_set = {z2, z3}
            orig_pred = lambda r, s=orig_set, t=thr: r["zone"] in s and r["score"] > t
            cf_pred = lambda r, s=cf_set, t=thr: r["zone"] in s and r["score"] > t
            sort_key = lambda r: tuple(-ord(c) for c in r["id"])
            z_orig_str = ", ".join(f'"{z}"' for z in sorted(orig_set))
            z_cf_str = ", ".join(f'"{z}"' for z in sorted(cf_set))
            orig_rule = f"zone in {{{z_orig_str}}} and score > {thr}"
            cf_rule = f"zone in {{{z_cf_str}}} and score > {thr}"
            sort_text = "id descending"
            cf_note = f"Replaced zone {z1} with {z3} in the filter set."
        else:
            t1, t2 = rng.sample(PILOT_JT_TIERS, 2)
            tset = {t1, t2}
            t_str = ", ".join(f'"{t}"' for t in sorted(tset))
            orig_pred = lambda r, s=tset: r["tier"] in s and r["score"] % 2 == 0
            cf_pred = lambda r, s=tset: r["tier"] in s and r["score"] % 2 == 1
            sort_key = lambda r: (r["score"], r["id"])
            orig_rule = f"tier in {{{t_str}}} and score is even"
            cf_rule = f"tier in {{{t_str}}} and score is odd"
            sort_text = "score ascending, then id ascending"
            cf_note = "Flipped score parity requirement from even to odd."

        # For data-perturbation diversity on odd pilot worlds, perturb a single record
        # when using zone_not_tier or tier_score_between if convenient — here we use
        # clean causal predicate flips guaranteeing all 4 output fields shift.
        orig_ans = _eval_jt(records, orig_pred, sort_key)
        cf_ans = _eval_jt(records, cf_pred, sort_key)
        if orig_ans and cf_ans and _jt_outputs_strongly_distinct(orig_ans, cf_ans):
            out = []
            for variant, rule, ans in [
                ("orig", orig_rule, orig_ans),
                ("cf", cf_rule, cf_ans),
            ]:
                pc, pch = _format_jt_prompts(records, rule, sort_text)
                out.append(
                    {
                        "case_id": f"{world_id}_{variant}",
                        "world_id": world_id,
                        "split": "pilot",
                        "variant": variant,
                        "domain": "json_transform",
                        "template_id": template_id,
                        "prompt_completion": pc,
                        "prompt_chat": pch,
                        "reference_output": json.dumps(ans, separators=(", ", ": ")),
                        "oracle_spec": {
                            "expected": ans,
                            "record_count": len(records),
                            "rule": rule,
                            "sort": sort_text,
                        },
                        "max_new_tokens": 256,
                        "cf_note": cf_note,
                    }
                )
            return out
    raise RuntimeError(f"Failed to generate pilot json_transform world {world_id}")


# ---------------------------------------------------------------------------
# Domain 2: graph_path
# ---------------------------------------------------------------------------

def _all_paths_to_sinks(edges: list[list[str]], start: str) -> list[list[str]]:
    adj: dict[str, list[str]] = {}
    nodes: set[str] = set()
    for u, v in edges:
        adj.setdefault(u, []).append(v)
        nodes.add(u)
        nodes.add(v)
    sinks = {n for n in nodes if not adj.get(n)}
    results: list[list[str]] = []
    stack: list[tuple[str, list[str]]] = [(start, [start])]
    while stack:
        node, path = stack.pop()
        if node in sinks:
            results.append(path)
            continue
        for nxt in adj.get(node, []):
            if nxt in path:
                raise AssertionError("Unexpected cycle in DAG graph_path instance")
            stack.append((nxt, path + [nxt]))
    return results


def _graph_sinks(edges: list[list[str]]) -> list[str]:
    outdeg: dict[str, int] = {}
    nodes: set[str] = set()
    for u, v in edges:
        outdeg[u] = outdeg.get(u, 0) + 1
        nodes.add(u)
        nodes.add(v)
    return sorted(n for n in nodes if outdeg.get(n, 0) == 0)


def _format_gp_prompts(
    split: str,
    start: str,
    edges: list[list[str]],
    node_tags: dict[str, int],
) -> tuple[str, str]:
    if split == "dev":
        edges_block = "\n".join(f"{u} -> {v}" for u, v in edges)
        graph_label = "Directed edges (src -> dst):"
    else:
        edges_block = json.dumps(edges, separators=(", ", ": "))
        graph_label = "Directed edges as JSON [src, dst] pairs:"

    tags_str = json.dumps(node_tags, separators=(", ", ": "))
    spec = (
        "Trace the unique directed path from the start node to a terminal sink (a node with out-degree 0).\n"
        "Return a single-line JSON object with exact keys "
        '{"path": [...], "hops": K, "terminal_tag": T}.\n'
        "- path: ordered list of nodes from start to the terminal sink.\n"
        "- hops: number of edges in path (len(path) - 1).\n"
        "- terminal_tag: integer tag of the terminal sink node.\n\n"
        f"Start node: {start}\n"
        f"Node tags: {tags_str}\n"
        f"{graph_label}\n{edges_block}\n"
    )
    prompt_completion = spec + "\nOutput:\n"
    prompt_chat = spec + "\nRespond with ONLY the single-line JSON object, with no extra commentary."
    return prompt_completion, prompt_chat


def _build_gp_world(split: str, idx: int, rng: random.Random) -> list[dict[str, Any]]:
    prefix = DEV_GP_PREFIXES[idx] if split == "dev" else PILOT_GP_PREFIXES[idx]
    world_id = f"{split}_graph_path_{idx + 1:02d}"
    hops_choices = [4, 5, 6]
    orig_hops = hops_choices[idx % 3]
    cf_hops_options = [h for h in hops_choices if h != orig_hops]
    target_cf_hops = cf_hops_options[idx % len(cf_hops_options)]
    rewire_hop = 1 if idx % 2 == 0 else 2

    if split == "dev":
        template_id = f"dev_gp_arrow_{orig_hops}hop_rw{rewire_hop}"
    else:
        template_id = f"pilot_gp_pairs_{orig_hops}hop_rw{rewire_hop}"

    for _attempt in range(300):
        # Main path nodes: orig_hops + 1 nodes
        n_main = orig_hops + 1
        # Alternative branch after rewire_hop reaches a different sink with target_cf_hops total
        n_alt = target_cf_hops - rewire_hop
        assert n_alt >= 2

        # 2 additional distractor chains giving 3 or 4 total sinks
        n_extra_sinks = rng.choice([2, 3])
        extra_lens = [rng.randint(3, 5) for _ in range(n_extra_sinks)]

        total_nodes = n_main + n_alt + sum(extra_lens)
        # Ensure total edges can sit cleanly in [16, 24]
        base_edge_count = (n_main - 1) + n_alt + sum(L - 1 for L in extra_lens)
        if not (13 <= base_edge_count <= 22):
            continue

        node_ids = [f"{prefix}{k:02d}" for k in rng.sample(range(10, 99), total_nodes)]
        cursor = 0
        main_nodes = node_ids[cursor: cursor + n_main]
        cursor += n_main
        alt_nodes = node_ids[cursor: cursor + n_alt]
        cursor += n_alt
        extra_chains: list[list[str]] = []
        for L in extra_lens:
            extra_chains.append(node_ids[cursor: cursor + L])
            cursor += L

        start = main_nodes[0]
        rewire_src = main_nodes[rewire_hop]
        orig_nxt = main_nodes[rewire_hop + 1]
        cf_nxt = alt_nodes[0]

        base_edges: list[tuple[str, str]] = []
        # Main chain edges except the rewired edge
        for i in range(n_main - 1):
            if i != rewire_hop:
                base_edges.append((main_nodes[i], main_nodes[i + 1]))
        # Alt branch chain (head is alt_nodes[0], tail is a distinct sink)
        for i in range(n_alt - 1):
            base_edges.append((alt_nodes[i], alt_nodes[i + 1]))
        # Extra distractor chains
        for ch in extra_chains:
            for i in range(len(ch) - 1):
                base_edges.append((ch[i], ch[i + 1]))

        # Add safe decoy incoming edges from NON-start-reachable distractor non-sinks
        # into main suffix or alt_nodes or other extra chains (never creating a fork
        # from any node reachable from start, and never giving any sink an outgoing edge!).
        extra_non_sinks = [n for ch in extra_chains for n in ch[:-1]]
        targets = main_nodes[rewire_hop + 1:] + alt_nodes + [n for ch in extra_chains for n in ch[1:]]
        existing = set(base_edges) | {(rewire_src, orig_nxt), (rewire_src, cf_nxt)}
        # Keep DAG property by assigning strict layer ordering: extra_chain i -> only strictly later or main/alt
        decoy_candidates: list[tuple[str, str]] = []
        for ci, ch in enumerate(extra_chains):
            for pos, src in enumerate(ch[:-1]):
                for dst in main_nodes[rewire_hop + 1:]:
                    if (src, dst) not in existing:
                        decoy_candidates.append((src, dst))
                for dst in alt_nodes:
                    if (src, dst) not in existing:
                        decoy_candidates.append((src, dst))
                for cj in range(ci + 1, len(extra_chains)):
                    for dst in extra_chains[cj]:
                        if (src, dst) not in existing:
                            decoy_candidates.append((src, dst))

        rng.shuffle(decoy_candidates)
        target_total_edges = rng.randint(16, 24)
        # Recall: orig/cf each add 1 edge (the rewired edge)
        needed_decoys = target_total_edges - (len(base_edges) + 1)
        if needed_decoys < 0 or needed_decoys > len(decoy_candidates):
            continue

        chosen_decoys = decoy_candidates[:needed_decoys]
        orig_edges = [[u, v] for (u, v) in base_edges + [(rewire_src, orig_nxt)] + chosen_decoys]
        cf_edges = [[u, v] for (u, v) in base_edges + [(rewire_src, cf_nxt)] + chosen_decoys]

        if not (16 <= len(orig_edges) <= 24 and 16 <= len(cf_edges) <= 24):
            continue

        orig_sinks = _graph_sinks(orig_edges)
        cf_sinks = _graph_sinks(cf_edges)
        if len(orig_sinks) not in (3, 4) or len(cf_sinks) not in (3, 4):
            continue

        # Assign distinct tags to sinks (within 1..9), random tags 1..9 to non-sinks
        all_sinks = sorted(set(orig_sinks) | set(cf_sinks))
        if len(all_sinks) > 9:
            continue
        sink_tag_vals = rng.sample(range(1, 10), len(all_sinks))
        node_tags: dict[str, int] = {}
        for n in sorted(node_ids):
            node_tags[n] = rng.randint(1, 9)
        for s_node, tag_val in zip(all_sinks, sink_tag_vals):
            node_tags[s_node] = tag_val

        orig_paths = _all_paths_to_sinks(orig_edges, start)
        cf_paths = _all_paths_to_sinks(cf_edges, start)
        if len(orig_paths) != 1 or len(cf_paths) != 1:
            continue
        orig_path = orig_paths[0]
        cf_path = cf_paths[0]
        if (
            len(orig_path) - 1 != orig_hops
            or len(cf_path) - 1 != target_cf_hops
            or orig_path[-1] == cf_path[-1]
            or node_tags[orig_path[-1]] == node_tags[cf_path[-1]]
        ):
            continue

        rng.shuffle(orig_edges)
        rng.shuffle(cf_edges)

        cf_note = (
            f"Rewired hop {rewire_hop} from {rewire_src}->{orig_nxt} "
            f"to {rewire_src}->{cf_nxt}, diverting to sink {cf_path[-1]} "
            f"({target_cf_hops} hops vs {orig_hops} hops)."
        )

        out = []
        for variant, edges, path in [
            ("orig", orig_edges, orig_path),
            ("cf", cf_edges, cf_path),
        ]:
            ans = {
                "path": path,
                "hops": len(path) - 1,
                "terminal_tag": node_tags[path[-1]],
            }
            pc, pch = _format_gp_prompts(split, start, edges, node_tags)
            sinks = _graph_sinks(edges)
            out.append(
                {
                    "case_id": f"{world_id}_{variant}",
                    "world_id": world_id,
                    "split": split,
                    "variant": variant,
                    "domain": "graph_path",
                    "template_id": template_id,
                    "prompt_completion": pc,
                    "prompt_chat": pch,
                    "reference_output": json.dumps(ans, separators=(", ", ": ")),
                    "oracle_spec": {
                        "start": start,
                        "edges": edges,
                        "sinks": sinks,
                        "node_tags": node_tags,
                        "expected_path": path,
                        "expected_hops": len(path) - 1,
                        "expected_terminal_tag": node_tags[path[-1]],
                        "rewire_hop": rewire_hop,
                    },
                    "max_new_tokens": 256,
                    "cf_note": cf_note,
                }
            )
        return out
    raise RuntimeError(f"Failed to generate {split} graph_path world {world_id}")


# ---------------------------------------------------------------------------
# Domain 3: code_patch (24 strictly disjoint algorithmic families)
# ---------------------------------------------------------------------------

def _cp_case(
    split: str,
    idx: int,
    family: str,
    fn_name: str,
    starter_code: str,
    orig_spec: str,
    cf_spec: str,
    orig_ref: str,
    cf_ref: str,
    orig_tests: list[tuple[list[Any], Any]],
    cf_tests: list[tuple[list[Any], Any]],
    cf_note: str,
) -> list[dict[str, Any]]:
    world_id = f"{split}_code_patch_{idx + 1:02d}"
    template_id = f"{split}_cp_{family}"
    out = []
    for variant, spec_text, ref_code, tests in [
        ("orig", orig_spec, orig_ref, orig_tests),
        ("cf", cf_spec, cf_ref, cf_tests),
    ]:
        body = (
            f"Fix and adapt the Python function `{fn_name}` to satisfy the specification below.\n"
            "Do not import external or OS/IO libraries; pure Python only.\n\n"
            f"Specification:\n{spec_text}\n\n"
            f"Starter (buggy) code:\n```python\n{starter_code.strip()}\n```\n"
        )
        prompt_completion = body + f"\nCorrected Python function:\n```python\n"
        prompt_chat = body + "\nRespond with ONLY the corrected Python function inside a ```python code block."
        encoded_tests = [
            {"args": encode_val(args), "expected": encode_val(exp)}
            for args, exp in tests
        ]
        out.append(
            {
                "case_id": f"{world_id}_{variant}",
                "world_id": world_id,
                "split": split,
                "variant": variant,
                "domain": "code_patch",
                "template_id": template_id,
                "prompt_completion": prompt_completion,
                "prompt_chat": prompt_chat,
                "reference_output": ref_code.strip(),
                "oracle_spec": {
                    "fn_name": fn_name,
                    "family": family,
                    "tests": encoded_tests,
                },
                "max_new_tokens": 384,
                "cf_note": cf_note,
            }
        )
    return out


def _build_dev_code_patch_worlds() -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []

    # 1. rle_compress
    items.extend(_cp_case(
        "dev", 0, "rle_compress", "compress_runs",
        """def compress_runs(text):
    if not text:
        return ""
    out = []
    cur = text[0]
    cnt = 0
    for ch in text[1:]:
        if ch == cur:
            cnt += 1
        else:
            out.append(f"{cur}{cnt}")
            cur = ch
            cnt = 1
    return "".join(out)""",
        "Run-length encode ASCII letter string `text`. Emit EVERY run as `<char><count>`, including runs of length 1 (e.g. \"aaab\" -> \"a3b1\"). Empty string returns \"\".",
        "Run-length encode ASCII letter string `text`. Emit `<char><count>` when `count >= 2`, and emit bare `<char>` (omitting \"1\") when `count == 1` (e.g. \"aaab\" -> \"a3b\"). Empty string returns \"\".",
        """def compress_runs(text):
    if not text:
        return ""
    out = []
    cur = text[0]
    cnt = 1
    for ch in text[1:]:
        if ch == cur:
            cnt += 1
        else:
            out.append(f"{cur}{cnt}")
            cur = ch
            cnt = 1
    out.append(f"{cur}{cnt}")
    return "".join(out)""",
        """def compress_runs(text):
    if not text:
        return ""
    out = []
    cur = text[0]
    cnt = 1
    for ch in text[1:]:
        if ch == cur:
            cnt += 1
        else:
            out.append(cur if cnt == 1 else f"{cur}{cnt}")
            cur = ch
            cnt = 1
    out.append(cur if cnt == 1 else f"{cur}{cnt}")
    return "".join(out)""",
        [
            ([""], ""),
            (["a"], "a1"),
            (["aaab"], "a3b1"),
            (["abc"], "a1b1c1"),
            (["wwbbww"], "w2b2w2"),
            (["xxyyyyzzq"], "x2y4z2q1"),
        ],
        [
            ([""], ""),
            (["a"], "a"),
            (["aaab"], "a3b"),
            (["abc"], "abc"),
            (["wwbbww"], "w2b2w2"),
            (["xxyyyyzzq"], "x2y4z2q"),
        ],
        "Singleton run encoding switched from explicit '<char>1' to omitting '1'.",
    ))

    # 2. balanced_brackets
    items.extend(_cp_case(
        "dev", 1, "balanced_brackets", "check_delims",
        """def check_delims(s):
    depth = 0
    for ch in s:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth < 0:
                return False
    return True""",
        "Return True if brackets `()`, `[]`, `{}` in `s` are properly nested and balanced. Ignore any non-bracket characters. Empty string returns True.",
        "Return True if brackets `()`, `[]`, `{}` in `s` are properly nested and balanced AND `s` contains NO non-bracket characters at all (any other character causes False). Empty string returns True.",
        """def check_delims(s):
    pairs = {")": "(", "]": "[", "}": "{"}
    opens = set(pairs.values())
    stack = []
    for ch in s:
        if ch in opens:
            stack.append(ch)
        elif ch in pairs:
            if not stack or stack.pop() != pairs[ch]:
                return False
    return not stack""",
        """def check_delims(s):
    pairs = {")": "(", "]": "[", "}": "{"}
    opens = set(pairs.values())
    stack = []
    for ch in s:
        if ch in opens:
            stack.append(ch)
        elif ch in pairs:
            if not stack or stack.pop() != pairs[ch]:
                return False
        else:
            return False
    return not stack""",
        [
            ([""], True),
            (["([]){}"], True),
            (["a(b[c]d)e"], True),
            (["([)]"], False),
            (["(()"], False),
            (["x]"], False),
        ],
        [
            ([""], True),
            (["([]){}"], True),
            (["a(b[c]d)e"], False),
            (["([)]"], False),
            ([" "], False),
            (["{[]}"], True),
        ],
        "Non-bracket characters switched from ignored to rejected.",
    ))

    # 3. interval_union
    items.extend(_cp_case(
        "dev", 2, "interval_union", "merge_spans",
        """def merge_spans(spans):
    if not spans:
        return []
    merged = [list(spans[0])]
    for s, e in spans[1:]:
        if s <= merged[-1][1]:
            merged[-1][1] = e
        else:
            merged.append([s, e])
    return [tuple(x) for x in merged]""",
        "Given a list of integer intervals `(start, end)` with `start <= end`, return merged intervals as a sorted list of `(start, end)` tuples. Touching intervals where `next_start == cur_end` DO merge (e.g. `[(1, 3), (3, 5)]` -> `[(1, 5)]`).",
        "Given a list of integer intervals `(start, end)` with `start <= end`, return merged intervals as a sorted list of `(start, end)` tuples. Touching intervals where `next_start == cur_end` do NOT merge; only strictly overlapping intervals (`next_start < cur_end`) merge (e.g. `[(1, 3), (3, 5)]` -> `[(1, 3), (3, 5)]`).",
        """def merge_spans(spans):
    if not spans:
        return []
    ordered = sorted(spans, key=lambda x: (x[0], x[1]))
    merged = [[ordered[0][0], ordered[0][1]]]
    for s, e in ordered[1:]:
        if s <= merged[-1][1]:
            if e > merged[-1][1]:
                merged[-1][1] = e
        else:
            merged.append([s, e])
    return [(a, b) for a, b in merged]""",
        """def merge_spans(spans):
    if not spans:
        return []
    ordered = sorted(spans, key=lambda x: (x[0], x[1]))
    merged = [[ordered[0][0], ordered[0][1]]]
    for s, e in ordered[1:]:
        if s < merged[-1][1]:
            if e > merged[-1][1]:
                merged[-1][1] = e
        else:
            merged.append([s, e])
    return [(a, b) for a, b in merged]""",
        [
            ([[]], []),
            ([[(3, 5), (1, 3)]], [(1, 5)]),
            ([[(1, 6), (2, 4)]], [(1, 6)]),
            ([[(5, 7), (1, 2), (2, 4)]], [(1, 4), (5, 7)]),
            ([[(1, 2), (3, 4)]], [(1, 2), (3, 4)]),
            ([[(2, 2), (2, 5)]], [(2, 5)]),
        ],
        [
            ([[]], []),
            ([[(3, 5), (1, 3)]], [(1, 3), (3, 5)]),
            ([[(1, 6), (2, 4)]], [(1, 6)]),
            ([[(5, 7), (1, 2), (2, 4)]], [(1, 2), (2, 4), (5, 7)]),
            ([[(1, 4), (3, 6)]], [(1, 6)]),
            ([[(2, 2), (2, 5)]], [(2, 2), (2, 5)]),
        ],
        "Touching-interval merge condition switched from '<=' to strict '<'.",
    ))

    # 4. bounded_fifo_cache
    items.extend(_cp_case(
        "dev", 3, "bounded_fifo_cache", "simulate_fifo_steps",
        """def simulate_fifo_steps(cap, keys):
    cache = []
    hits = 0
    for k in keys:
        if k in cache:
            hits += 1
        else:
            cache.append(k)
    return (cache, hits)""",
        "Simulate a bounded FIFO cache of capacity `cap >= 1` over `keys`. On a hit, increment `hits` and do NOT change cache order. On a miss, if full evict the oldest entry (index 0), then append `k`. Return `(final_cache_list, hits)`.",
        "Simulate a bounded LRU cache of capacity `cap >= 1` over `keys`. On a hit, increment `hits` and move `k` to the most-recent end (index -1). On a miss, if full evict the least-recently-used entry (index 0), then append `k`. Return `(final_cache_list, hits)`.",
        """def simulate_fifo_steps(cap, keys):
    cache = []
    hits = 0
    for k in keys:
        if k in cache:
            hits += 1
        else:
            if len(cache) >= cap:
                cache.pop(0)
            cache.append(k)
    return (cache, hits)""",
        """def simulate_fifo_steps(cap, keys):
    cache = []
    hits = 0
    for k in keys:
        if k in cache:
            hits += 1
            cache.remove(k)
            cache.append(k)
        else:
            if len(cache) >= cap:
                cache.pop(0)
            cache.append(k)
    return (cache, hits)""",
        [
            ([2, ["a", "b", "a", "c"]], (["b", "c"], 1)),
            ([3, ["a", "b", "c", "a", "d"]], (["b", "c", "d"], 1)),
            ([2, []], ([], 0)),
            ([1, ["x", "x", "y", "y"]], (["y"], 2)),
            ([2, ["a", "b", "a", "c", "b"]], (["b", "c"], 2)),
            ([3, ["p", "q", "p", "r", "s", "q"]], (["q", "r", "s"], 2)),
        ],
        [
            ([2, ["a", "b", "a", "c"]], (["a", "c"], 1)),
            ([3, ["a", "b", "c", "a", "d"]], (["c", "a", "d"], 1)),
            ([2, []], ([], 0)),
            ([1, ["x", "x", "y", "y"]], (["y"], 2)),
            ([2, ["a", "b", "a", "c", "b"]], (["c", "b"], 1)),
            ([3, ["p", "q", "p", "r", "s", "q"]], (["r", "s", "q"], 1)),
        ],
        "Eviction policy switched from FIFO to LRU (hit promotes key to end).",
    ))

    # 5. sparse_dot_product
    items.extend(_cp_case(
        "dev", 4, "sparse_dot_product", "sparse_inner",
        """def sparse_inner(a, b):
    i = 0
    j = 0
    total = 0
    while i < len(a):
        if a[i][0] == b[j][0]:
            total += a[i][1] * b[j][1]
            i += 1
        elif a[i][0] < b[j][0]:
            j += 1
        else:
            i += 1
    return total""",
        "Given two sparse vectors `a` and `b` as lists of `(index, value)` pairs sorted strictly by `index`, return the inner product summing `va * vb` for all pairs where `ia == ib`.",
        "Given two sparse vectors `a` and `b` as lists of `(index, value)` pairs sorted strictly by `index`, return the shifted cross-correlation summing `va * vb` for all pairs where `ia + 1 == ib`.",
        """def sparse_inner(a, b):
    i = 0
    j = 0
    total = 0
    while i < len(a) and j < len(b):
        if a[i][0] == b[j][0]:
            total += a[i][1] * b[j][1]
            i += 1
            j += 1
        elif a[i][0] < b[j][0]:
            i += 1
        else:
            j += 1
    return total""",
        """def sparse_inner(a, b):
    i = 0
    j = 0
    total = 0
    while i < len(a) and j < len(b):
        target = a[i][0] + 1
        if target == b[j][0]:
            total += a[i][1] * b[j][1]
            i += 1
            j += 1
        elif target < b[j][0]:
            i += 1
        else:
            j += 1
    return total""",
        [
            ([[(0, 2), (2, 3)], [(0, 4), (2, 5)]], 23),
            ([[], [(1, 7)]], 0),
            ([[(1, 3), (4, -2)], [(2, 5), (5, 4)]], 0),
            ([[(0, 1), (1, 2), (3, 4)], [(1, 3), (2, 5), (3, 2)]], 14),
            ([[(10, 5)], [(10, -3)]], -15),
            ([[(1, 2), (5, 6)], [(0, 1), (1, 1), (6, 2)]], 2),
        ],
        [
            ([[(0, 2), (2, 3)], [(0, 4), (2, 5)]], 0),
            ([[], [(1, 7)]], 0),
            ([[(1, 3), (4, -2)], [(2, 5), (5, 4)]], 7),
            ([[(0, 1), (1, 2), (3, 4)], [(1, 3), (2, 5), (3, 2)]], 13),
            ([[(10, 5)], [(10, -3)]], 0),
            ([[(1, 2), (5, 6)], [(0, 1), (1, 1), (6, 2)]], 12),
        ],
        "Index match condition shifted from ia == ib to ia + 1 == ib.",
    ))

    # 6. monotonic_next_greater
    items.extend(_cp_case(
        "dev", 5, "monotonic_next_greater", "next_peak_values",
        """def next_peak_values(nums):
    res = [0] * len(nums)
    stack = []
    for i, val in enumerate(nums):
        if stack and nums[stack[-1]] < val:
            idx = stack.pop()
            res[idx] = val
        stack.append(i)
    return res""",
        "For each index `i` in `nums`, return the first value to its right that is STRICTLY GREATER (`nums[j] > nums[i]`), or `-1` if no such value exists.",
        "For each index `i` in `nums`, return the first value to its right that is GREATER OR EQUAL (`nums[j] >= nums[i]`), or `-1` if no such value exists.",
        """def next_peak_values(nums):
    res = [-1] * len(nums)
    stack = []
    for i, val in enumerate(nums):
        while stack and val > nums[stack[-1]]:
            res[stack.pop()] = val
        stack.append(i)
    return res""",
        """def next_peak_values(nums):
    res = [-1] * len(nums)
    stack = []
    for i, val in enumerate(nums):
        while stack and val >= nums[stack[-1]]:
            res[stack.pop()] = val
        stack.append(i)
    return res""",
        [
            ([[]], []),
            ([[2, 2, 3]], [3, 3, -1]),
            ([[5, 4, 3]], [-1, -1, -1]),
            ([[2, 1, 2, 4, 3]], [4, 2, 4, -1, -1]),
            ([[4, 4, 4]], [-1, -1, -1]),
            ([[3, 1, 3, 2, 2, 5]], [5, 3, 5, 5, 5, -1]),
        ],
        [
            ([[]], []),
            ([[2, 2, 3]], [2, 3, -1]),
            ([[5, 4, 3]], [-1, -1, -1]),
            ([[2, 1, 2, 4, 3]], [2, 2, 4, -1, -1]),
            ([[4, 4, 4]], [4, 4, -1]),
            ([[3, 1, 3, 2, 2, 5]], [3, 3, 5, 2, 5, -1]),
        ],
        "Next-element predicate switched from strict '>' to non-strict '>='.",
    ))

    # 7. version_compare
    items.extend(_cp_case(
        "dev", 6, "version_compare", "compare_semver",
        """def compare_semver(v1, v2):
    if v1 < v2:
        return -1
    if v1 > v2:
        return 1
    return 0""",
        "Compare two dot-separated non-negative integer version strings `v1` and `v2`, returning `-1`, `0`, or `1`. Missing trailing segments default to `0` (so `\"1.2\"` equals `\"1.2.0\"`).",
        "Compare two dot-separated non-negative integer version strings `v1` and `v2`, returning `-1`, `0`, or `1`. Do NOT zero-pad missing trailing segments: when all shared prefix segments are equal, the SHORTER version is strictly smaller (so `\"1.2\"` < `\"1.2.0\"`, and `\"1.2\"` == `\"1.2\"`).",
        """def compare_semver(v1, v2):
    p1 = [int(x) for x in v1.split(".")]
    p2 = [int(x) for x in v2.split(".")]
    n = max(len(p1), len(p2))
    for i in range(n):
        a = p1[i] if i < len(p1) else 0
        b = p2[i] if i < len(p2) else 0
        if a < b:
            return -1
        if a > b:
            return 1
    return 0""",
        """def compare_semver(v1, v2):
    p1 = [int(x) for x in v1.split(".")]
    p2 = [int(x) for x in v2.split(".")]
    for a, b in zip(p1, p2):
        if a < b:
            return -1
        if a > b:
            return 1
    if len(p1) < len(p2):
        return -1
    if len(p1) > len(p2):
        return 1
    return 0""",
        [
            (["1.2", "1.10"], -1),
            (["1.2", "1.2.0"], 0),
            (["2.0.0", "2.0"], 0),
            (["1.0.1", "1.0"], 1),
            (["0.9.5", "0.9.5"], 0),
            (["1.2.0.0", "1.2"], 0),
        ],
        [
            (["1.2", "1.10"], -1),
            (["1.2", "1.2.0"], -1),
            (["2.0.0", "2.0"], 1),
            (["1.0.1", "1.0"], 1),
            (["0.9.5", "0.9.5"], 0),
            (["1.2.0.0", "1.2"], 1),
        ],
        "Missing trailing segments switched from zero-padded equal to shorter-is-smaller.",
    ))

    # 8. two_pointer_subarray
    items.extend(_cp_case(
        "dev", 7, "two_pointer_subarray", "shortest_target_span",
        """def shortest_target_span(nums, target):
    left = 0
    total = 0
    best = 10**9
    for right, val in enumerate(nums):
        total += val
        if total >= target:
            best = min(best, right - left + 1)
            total -= nums[left]
            left += 1
    return best""",
        "Given a list of positive integers `nums` and an integer `target`, return the minimum length of a contiguous subarray whose sum is `>= target` (inclusive), or `0` if none exists.",
        "Given a list of positive integers `nums` and an integer `target`, return the minimum length of a contiguous subarray whose sum is strictly `> target`, or `0` if none exists.",
        """def shortest_target_span(nums, target):
    left = 0
    total = 0
    best = len(nums) + 1
    for right, val in enumerate(nums):
        total += val
        while total >= target and left <= right:
            best = min(best, right - left + 1)
            total -= nums[left]
            left += 1
    return 0 if best > len(nums) else best""",
        """def shortest_target_span(nums, target):
    left = 0
    total = 0
    best = len(nums) + 1
    for right, val in enumerate(nums):
        total += val
        while total > target and left <= right:
            best = min(best, right - left + 1)
            total -= nums[left]
            left += 1
    return 0 if best > len(nums) else best""",
        [
            ([[2, 3, 1, 2, 4, 3], 7], 2),
            ([[5], 5], 1),
            ([[1, 2, 3], 6], 3),
            ([[1, 1, 1], 5], 0),
            ([[], 1], 0),
            ([[2, 2, 2, 2], 4], 2),
        ],
        [
            ([[2, 3, 1, 2, 4, 3], 7], 3),
            ([[5], 5], 0),
            ([[1, 2, 3], 6], 0),
            ([[1, 1, 1], 5], 0),
            ([[], 1], 0),
            ([[2, 2, 2, 2], 4], 3),
        ],
        "Subarray sum threshold switched from '>=' to strict '>'.",
    ))

    return items


def _build_pilot_code_patch_worlds() -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []

    # 1. sliding_window_max
    items.extend(_cp_case(
        "pilot", 0, "sliding_window_max", "window_extremes",
        """def window_extremes(nums, k):
    out = []
    q = []
    for i, val in enumerate(nums):
        while q and q[0] < i - k:
            q.pop(0)
        while q and nums[q[-1]] < val:
            q.pop()
        q.append(i)
        if i >= k - 1:
            out.append(q[0])
    return out""",
        "Given integers `nums` and window size `k >= 1`, return a list containing the MAXIMUM value in each contiguous window of length `k`. If `k > len(nums)` or `nums` is empty, return `[]`.",
        "Given integers `nums` and window size `k >= 1`, return a list containing the MINIMUM value in each contiguous window of length `k`. If `k > len(nums)` or `nums` is empty, return `[]`.",
        """def window_extremes(nums, k):
    if not nums or k <= 0 or k > len(nums):
        return []
    out = []
    q = []
    for i, val in enumerate(nums):
        while q and q[0] <= i - k:
            q.pop(0)
        while q and nums[q[-1]] <= val:
            q.pop()
        q.append(i)
        if i >= k - 1:
            out.append(nums[q[0]])
    return out""",
        """def window_extremes(nums, k):
    if not nums or k <= 0 or k > len(nums):
        return []
    out = []
    q = []
    for i, val in enumerate(nums):
        while q and q[0] <= i - k:
            q.pop(0)
        while q and nums[q[-1]] >= val:
            q.pop()
        q.append(i)
        if i >= k - 1:
            out.append(nums[q[0]])
    return out""",
        [
            ([[1, 3, -1, -3, 5, 3, 6, 7], 3], [3, 3, 5, 5, 6, 7]),
            ([[4, 2, 1], 1], [4, 2, 1]),
            ([[4, 2, 1], 3], [4]),
            ([[1, 2], 5], []),
            ([[], 2], []),
            ([[9, 9, 2, 1, 8], 2], [9, 9, 2, 8]),
        ],
        [
            ([[1, 3, -1, -3, 5, 3, 6, 7], 3], [-1, -3, -3, -3, 3, 3]),
            ([[4, 2, 1], 1], [4, 2, 1]),
            ([[4, 2, 1], 3], [1]),
            ([[1, 2], 5], []),
            ([[], 2], []),
            ([[9, 9, 2, 1, 8], 2], [9, 2, 1, 1]),
        ],
        "Window aggregation flipped from maximum to minimum.",
    ))

    # 2. rle_decompress
    items.extend(_cp_case(
        "pilot", 1, "rle_decompress", "expand_encoded",
        """def expand_encoded(pairs):
    out = []
    for token, count in pairs:
        if count > 1:
            out.append(token * count)
    return out""",
        "Given a list of `(token, count)` pairs with `count >= 0`, expand every pair by repeating `token` exactly `count` times in a flat list, preserving input order.",
        "Given a list of `(token, count)` pairs with `count >= 0`, expand ONLY pairs where `count` is ODD (skip all pairs with even `count`), returning a flat list preserving input order.",
        """def expand_encoded(pairs):
    out = []
    for token, count in pairs:
        for _ in range(count):
            out.append(token)
    return out""",
        """def expand_encoded(pairs):
    out = []
    for token, count in pairs:
        if count % 2 == 1:
            for _ in range(count):
                out.append(token)
    return out""",
        [
            ([[]], []),
            ([[("a", 2), ("b", 1)]], ["a", "a", "b"]),
            ([[("x", 0), ("y", 3)]], ["y", "y", "y"]),
            ([[("m", 4)]], ["m", "m", "m", "m"]),
            ([[("k", 1), ("q", 2), ("z", 3)]], ["k", "q", "q", "z", "z", "z"]),
            ([[("p", 2), ("r", 4)]], ["p", "p", "r", "r", "r", "r"]),
        ],
        [
            ([[]], []),
            ([[("a", 2), ("b", 1)]], ["b"]),
            ([[("x", 0), ("y", 3)]], ["y", "y", "y"]),
            ([[("m", 4)]], []),
            ([[("k", 1), ("q", 2), ("z", 3)]], ["k", "z", "z", "z"]),
            ([[("p", 2), ("r", 4)]], []),
        ],
        "Added odd-count filter skipping runs with even count.",
    ))

    # 3. topo_degree_check
    items.extend(_cp_case(
        "pilot", 2, "topo_degree_check", "find_topo_ready",
        """def find_topo_ready(n, edges):
    indeg = [0] * n
    adj = [[] for _ in range(n)]
    for u, v in edges:
        adj[u].append(v)
        indeg[v] += 1
    ready = [i for i in range(n) if indeg[i] == 0]
    order = []
    while ready:
        node = ready.pop(0)
        order.append(node)
        for nxt in adj[node]:
            ready.append(nxt)
    return order""",
        "Given `n` nodes `0..n-1` and directed edges `(u, v)` meaning `u` must precede `v`, return a topological ordering picking the SMALLEST available zero-indegree node at each step. If a cycle prevents ordering all `n` nodes, return `[]`.",
        "Given `n` nodes `0..n-1` and directed edges `(u, v)` meaning `u` must precede `v`, return a topological ordering picking the LARGEST available zero-indegree node at each step. If a cycle prevents ordering all `n` nodes, return `[]`.",
        """def find_topo_ready(n, edges):
    indeg = [0] * n
    adj = [[] for _ in range(n)]
    for u, v in edges:
        adj[u].append(v)
        indeg[v] += 1
    ready = [i for i in range(n) if indeg[i] == 0]
    order = []
    while ready:
        ready.sort()
        node = ready.pop(0)
        order.append(node)
        for nxt in adj[node]:
            indeg[nxt] -= 1
            if indeg[nxt] == 0:
                ready.append(nxt)
    return order if len(order) == n else []""",
        """def find_topo_ready(n, edges):
    indeg = [0] * n
    adj = [[] for _ in range(n)]
    for u, v in edges:
        adj[u].append(v)
        indeg[v] += 1
    ready = [i for i in range(n) if indeg[i] == 0]
    order = []
    while ready:
        ready.sort()
        node = ready.pop()
        order.append(node)
        for nxt in adj[node]:
            indeg[nxt] -= 1
            if indeg[nxt] == 0:
                ready.append(nxt)
    return order if len(order) == n else []""",
        [
            ([3, []], [0, 1, 2]),
            ([4, [(0, 2), (1, 2), (2, 3)]], [0, 1, 2, 3]),
            ([4, [(2, 3), (0, 1)]], [0, 1, 2, 3]),
            ([2, [(0, 1), (1, 0)]], []),
            ([3, [(0, 1), (1, 2), (2, 1)]], []),
            ([5, [(0, 3), (1, 3), (2, 4)]], [0, 1, 2, 3, 4]),
        ],
        [
            ([3, []], [2, 1, 0]),
            ([4, [(0, 2), (1, 2), (2, 3)]], [1, 0, 2, 3]),
            ([4, [(2, 3), (0, 1)]], [2, 3, 0, 1]),
            ([2, [(0, 1), (1, 0)]], []),
            ([3, [(0, 1), (1, 2), (2, 1)]], []),
            ([5, [(0, 3), (1, 3), (2, 4)]], [2, 4, 1, 0, 3]),
        ],
        "Kahn tie-break switched from smallest ready node to largest ready node.",
    ))

    # 4. prefix_histogram_query
    items.extend(_cp_case(
        "pilot", 3, "prefix_histogram_query", "range_bucket_counts",
        """def range_bucket_counts(vals, queries):
    out = []
    for lo, hi in queries:
        cnt = 0
        for v in vals:
            if lo < v < hi:
                cnt += 1
        out.append(cnt)
    return out""",
        "Given integers `vals` and a list of `(lo, hi)` queries (`lo <= hi`), return for each query the count of elements `x` in `vals` satisfying the CLOSED range `lo <= x <= hi`.",
        "Given integers `vals` and a list of `(lo, hi)` queries (`lo <= hi`), return for each query the count of elements `x` in `vals` satisfying the HALF-OPEN range `lo <= x < hi`.",
        """def range_bucket_counts(vals, queries):
    out = []
    for lo, hi in queries:
        cnt = 0
        for v in vals:
            if lo <= v <= hi:
                cnt += 1
        out.append(cnt)
    return out""",
        """def range_bucket_counts(vals, queries):
    out = []
    for lo, hi in queries:
        cnt = 0
        for v in vals:
            if lo <= v < hi:
                cnt += 1
        out.append(cnt)
    return out""",
        [
            ([[1, 2, 2, 5, 7], [(2, 5), (1, 1), (6, 7)]], [3, 1, 1]),
            ([[], [(0, 10)]], [0]),
            ([[3, 3, 3], [(3, 3), (2, 3)]], [3, 3]),
            ([[-5, 0, 5], [(-5, 0), (0, 5)]], [2, 2]),
            ([[10, 20, 30], [(15, 19)]], [0]),
            ([[4, 1, 4, 2, 3], [(1, 4), (2, 3)]], [5, 2]),
        ],
        [
            ([[1, 2, 2, 5, 7], [(2, 5), (1, 1), (6, 7)]], [2, 0, 0]),
            ([[], [(0, 10)]], [0]),
            ([[3, 3, 3], [(3, 3), (2, 3)]], [0, 0]),
            ([[-5, 0, 5], [(-5, 0), (0, 5)]], [1, 1]),
            ([[10, 20, 30], [(15, 19)]], [0]),
            ([[4, 1, 4, 2, 3], [(1, 4), (2, 3)]], [3, 1]),
        ],
        "Range upper bound switched from closed [lo, hi] to half-open [lo, hi).",
    ))

    # 5. ring_buffer_slice
    items.extend(_cp_case(
        "pilot", 4, "ring_buffer_slice", "cyclic_window",
        """def cyclic_window(buf, start, length):
    return buf[start:start + length]""",
        "Given a non-empty list `buf`, integer `start` (may be negative or >= len), and integer `length >= 0`, return `length` elements stepping FORWARD modulo `len(buf)`: indices `(start + i) % len(buf)` for `i = 0..length-1`.",
        "Given a non-empty list `buf`, integer `start` (may be negative or >= len), and integer `length >= 0`, return `length` elements stepping BACKWARD modulo `len(buf)`: indices `(start - i) % len(buf)` for `i = 0..length-1`.",
        """def cyclic_window(buf, start, length):
    n = len(buf)
    return [buf[(start + i) % n] for i in range(length)]""",
        """def cyclic_window(buf, start, length):
    n = len(buf)
    return [buf[(start - i) % n] for i in range(length)]""",
        [
            ([["a", "b", "c", "d"], 2, 4], ["c", "d", "a", "b"]),
            ([["a", "b", "c"], -1, 2], ["c", "a"]),
            ([[10, 20, 30], 5, 5], [30, 10, 20, 30, 10]),
            ([[7], 0, 3], [7, 7, 7]),
            ([[1, 2, 3], 1, 0], []),
            ([[5, 6, 7, 8], 0, 3], [5, 6, 7]),
        ],
        [
            ([["a", "b", "c", "d"], 2, 4], ["c", "b", "a", "d"]),
            ([["a", "b", "c"], -1, 2], ["c", "b"]),
            ([[10, 20, 30], 5, 5], [30, 20, 10, 30, 20]),
            ([[7], 0, 3], [7, 7, 7]),
            ([[1, 2, 3], 1, 0], []),
            ([[5, 6, 7, 8], 0, 3], [5, 8, 7]),
        ],
        "Ring buffer wrap direction reversed from forward to backward.",
    ))

    # 6. csv_quoted_split
    items.extend(_cp_case(
        "pilot", 5, "csv_quoted_split", "parse_delim_line",
        """def parse_delim_line(line):
    return line.split(",")""",
        "Split a single CSV `line` into a list of field strings. Fields enclosed in double quotes may contain commas and escaped quotes `\"\"` (representing a literal `\"`). TRIM leading/trailing spaces on UNQUOTED fields only; preserve spaces inside quoted fields.",
        "Split a single CSV `line` into a list of field strings. Fields enclosed in double quotes may contain commas and escaped quotes `\"\"` (representing a literal `\"`). Do NOT trim whitespace on ANY field (preserve spaces verbatim on both quoted and unquoted fields).",
        """def parse_delim_line(line):
    if line == "":
        return [""]
    fields = []
    cur = []
    in_quotes = False
    was_quoted = False
    i = 0
    while i < len(line):
        ch = line[i]
        if in_quotes:
            if ch == '"':
                if i + 1 < len(line) and line[i + 1] == '"':
                    cur.append('"')
                    i += 1
                else:
                    in_quotes = False
            else:
                cur.append(ch)
        else:
            if ch == '"':
                in_quotes = True
                was_quoted = True
            elif ch == ',':
                val = "".join(cur)
                fields.append(val if was_quoted else val.strip())
                cur = []
                was_quoted = False
            else:
                cur.append(ch)
        i += 1
    val = "".join(cur)
    fields.append(val if was_quoted else val.strip())
    return fields""",
        """def parse_delim_line(line):
    if line == "":
        return [""]
    fields = []
    cur = []
    in_quotes = False
    i = 0
    while i < len(line):
        ch = line[i]
        if in_quotes:
            if ch == '"':
                if i + 1 < len(line) and line[i + 1] == '"':
                    cur.append('"')
                    i += 1
                else:
                    in_quotes = False
            else:
                cur.append(ch)
        else:
            if ch == '"':
                in_quotes = True
            elif ch == ',':
                fields.append("".join(cur))
                cur = []
            else:
                cur.append(ch)
        i += 1
    fields.append("".join(cur))
    return fields""",
        [
            (['a, b , c'], ["a", "b", "c"]),
            (['"a, b"," c "'], ["a, b", " c "]),
            (['"he said ""hi""", ok '], ['he said "hi"', "ok"]),
            (['x,,y'], ["x", "", "y"]),
            (['""'], [""]),
            ([' leading,trailing '], ["leading", "trailing"]),
        ],
        [
            (['a, b , c'], ["a", " b ", " c"]),
            (['"a, b"," c "'], ["a, b", " c "]),
            (['"he said ""hi""", ok '], ['he said "hi"', " ok "]),
            (['x,,y'], ["x", "", "y"]),
            (['""'], [""]),
            ([' leading,trailing '], [" leading", "trailing "]),
        ],
        "Unquoted field trimming switched from strip() to preserving whitespace verbatim.",
    ))

    # 7. base_k_encode
    items.extend(_cp_case(
        "pilot", 6, "base_k_encode", "format_radix",
        """def format_radix(num, base):
    digits = "0123456789ABCDEF"
    out = []
    while num > 1:
        out.append(digits[num % (base - 1)])
        num //= base
    return "".join(out)""",
        "Convert non-negative integer `num` to its uppercase string representation in radix `base` (`2 <= base <= 16`) in standard MSB-first order (e.g. `format_radix(26, 16) == \"1A\"`, `format_radix(0, 2) == \"0\"`).",
        "Convert non-negative integer `num` to its uppercase string representation in radix `base` (`2 <= base <= 16`) in REVERSED LSB-first order (e.g. `format_radix(26, 16) == \"A1\"`, `format_radix(0, 2) == \"0\"`).",
        """def format_radix(num, base):
    if num == 0:
        return "0"
    digits = "0123456789ABCDEF"
    out = []
    while num > 0:
        out.append(digits[num % base])
        num //= base
    out.reverse()
    return "".join(out)""",
        """def format_radix(num, base):
    if num == 0:
        return "0"
    digits = "0123456789ABCDEF"
    out = []
    while num > 0:
        out.append(digits[num % base])
        num //= base
    return "".join(out)""",
        [
            ([0, 2], "0"),
            ([26, 16], "1A"),
            ([10, 2], "1010"),
            ([255, 16], "FF"),
            ([19, 3], "201"),
            ([100, 8], "144"),
        ],
        [
            ([0, 2], "0"),
            ([26, 16], "A1"),
            ([10, 2], "0101"),
            ([255, 16], "FF"),
            ([19, 3], "102"),
            ([100, 8], "441"),
        ],
        "Output digit order switched from MSB-first to LSB-first.",
    ))

    # 8. stable_dedup
    items.extend(_cp_case(
        "pilot", 7, "stable_dedup", "keep_unique_items",
        """def keep_unique_items(items):
    return list(set(items))""",
        "Deduplicate `items` preserving relative order by keeping the FIRST occurrence of each distinct item.",
        "Deduplicate `items` preserving relative order by keeping the LAST occurrence of each distinct item (ordered by where those last occurrences appear).",
        """def keep_unique_items(items):
    seen = set()
    out = []
    for x in items:
        if x not in seen:
            seen.add(x)
            out.append(x)
    return out""",
        """def keep_unique_items(items):
    seen = set()
    out = []
    for x in reversed(items):
        if x not in seen:
            seen.add(x)
            out.append(x)
    out.reverse()
    return out""",
        [
            ([[]], []),
            ([[3, 1, 2, 1, 3, 4]], [3, 1, 2, 4]),
            ([["b", "a", "b", "c", "a"]], ["b", "a", "c"]),
            ([[7, 7, 7]], [7]),
            ([[1, 2, 3]], [1, 2, 3]),
            ([[5, 4, 3, 4, 5]], [5, 4, 3]),
        ],
        [
            ([[]], []),
            ([[3, 1, 2, 1, 3, 4]], [2, 1, 3, 4]),
            ([["b", "a", "b", "c", "a"]], ["b", "c", "a"]),
            ([[7, 7, 7]], [7]),
            ([[1, 2, 3]], [1, 2, 3]),
            ([[5, 4, 3, 4, 5]], [3, 4, 5]),
        ],
        "Tie retention switched from keeping first occurrence to keeping last occurrence.",
    ))

    # 9. protocol_fsm_validator
    items.extend(_cp_case(
        "pilot", 8, "protocol_fsm_validator", "validate_signal_seq",
        """def validate_signal_seq(events):
    state = "IDLE"
    for ev in events:
        if ev == "OPEN":
            state = "OPENED"
        elif ev == "CLOSE":
            return True
    return state == "OPENED\"""",
        "Validate protocol event list `events` starting in state `IDLE` and requiring final state `IDLE`. Valid transitions: `IDLE` + `OPEN` -> `READY`; `READY` + `DATA` -> `WAIT_ACK`; `WAIT_ACK` + `ACK` -> `READY`; `READY` + `CLOSE` -> `IDLE`. Reject consecutive `DATA` without an intervening `ACK`, and reject empty lists as valid (`[]` -> True).",
        "Validate protocol event list `events` starting in state `IDLE` and requiring final state `IDLE`. Valid transitions: `IDLE` + `OPEN` -> `READY`; `READY` + `DATA` -> `UNACKED`; `UNACKED` + `DATA` -> `UNACKED` (consecutive `DATA` allowed!); `UNACKED` + `ACK` -> `READY`; `READY` + `CLOSE` -> `IDLE`. Note: at least one `ACK` is required after any `DATA` before `CLOSE`. Empty list returns True.",
        """def validate_signal_seq(events):
    state = "IDLE"
    for ev in events:
        if state == "IDLE":
            if ev == "OPEN":
                state = "READY"
            else:
                return False
        elif state == "READY":
            if ev == "DATA":
                state = "WAIT_ACK"
            elif ev == "CLOSE":
                state = "IDLE"
            else:
                return False
        elif state == "WAIT_ACK":
            if ev == "ACK":
                state = "READY"
            else:
                return False
    return state == "IDLE\"""",
        """def validate_signal_seq(events):
    state = "IDLE"
    for ev in events:
        if state == "IDLE":
            if ev == "OPEN":
                state = "READY"
            else:
                return False
        elif state == "READY":
            if ev == "DATA":
                state = "UNACKED"
            elif ev == "CLOSE":
                state = "IDLE"
            else:
                return False
        elif state == "UNACKED":
            if ev == "DATA":
                state = "UNACKED"
            elif ev == "ACK":
                state = "READY"
            else:
                return False
    return state == "IDLE\"""",
        [
            ([[]], True),
            ([["OPEN", "CLOSE"]], True),
            ([["OPEN", "DATA", "ACK", "CLOSE"]], True),
            ([["OPEN", "DATA", "DATA", "ACK", "CLOSE"]], False),
            ([["OPEN", "DATA", "CLOSE"]], False),
            ([["CLOSE"]], False),
        ],
        [
            ([[]], True),
            ([["OPEN", "CLOSE"]], True),
            ([["OPEN", "DATA", "ACK", "CLOSE"]], True),
            ([["OPEN", "DATA", "DATA", "ACK", "CLOSE"]], True),
            ([["OPEN", "DATA", "CLOSE"]], False),
            ([["OPEN", "DATA", "ACK", "DATA", "DATA", "ACK", "CLOSE"]], True),
        ],
        "FSM switched from strict stop-and-wait (one DATA per ACK) to allowing batched DATA before ACK.",
    ))

    # 10. matrix_spiral_ring
    items.extend(_cp_case(
        "pilot", 9, "matrix_spiral_ring", "trace_border_walk",
        """def trace_border_walk(grid):
    top = grid[0]
    right = [row[-1] for row in grid]
    bottom = list(reversed(grid[-1]))
    left = [row[0] for row in reversed(grid)]
    return top + right + bottom + left""",
        "Given a non-empty rectangular 2D list `grid`, return the elements along its outer border in CLOCKWISE order starting at `(0, 0)`, without repeating any cell (handle 1-row and 1-column grids cleanly).",
        "Given a non-empty rectangular 2D list `grid`, return the elements along its outer border in COUNTER-CLOCKWISE order starting at `(0, 0)`, without repeating any cell (handle 1-row and 1-column grids cleanly).",
        """def trace_border_walk(grid):
    r = len(grid)
    c = len(grid[0])
    out = []
    for j in range(c):
        out.append(grid[0][j])
    for i in range(1, r):
        out.append(grid[i][c - 1])
    if r > 1:
        for j in range(c - 2, -1, -1):
            out.append(grid[r - 1][j])
    if c > 1:
        for i in range(r - 2, 0, -1):
            out.append(grid[i][0])
    return out""",
        """def trace_border_walk(grid):
    r = len(grid)
    c = len(grid[0])
    out = []
    for i in range(r):
        out.append(grid[i][0])
    for j in range(1, c):
        out.append(grid[r - 1][j])
    if c > 1:
        for i in range(r - 2, -1, -1):
            out.append(grid[i][c - 1])
    if r > 1:
        for j in range(c - 2, 0, -1):
            out.append(grid[0][j])
    return out""",
        [
            ([[[1, 2, 3], [4, 5, 6], [7, 8, 9]]], [1, 2, 3, 6, 9, 8, 7, 4]),
            ([[[1, 2, 3]]], [1, 2, 3]),
            ([[[1], [2], [3]]], [1, 2, 3]),
            ([[[42]]], [42]),
            ([[[1, 2], [3, 4]]], [1, 2, 4, 3]),
            ([[[1, 2, 3, 4], [5, 6, 7, 8]]], [1, 2, 3, 4, 8, 7, 6, 5]),
        ],
        [
            ([[[1, 2, 3], [4, 5, 6], [7, 8, 9]]], [1, 4, 7, 8, 9, 6, 3, 2]),
            ([[[1, 2, 3]]], [1, 2, 3]),
            ([[[1], [2], [3]]], [1, 2, 3]),
            ([[[42]]], [42]),
            ([[[1, 2], [3, 4]]], [1, 3, 4, 2]),
            ([[[1, 2, 3, 4], [5, 6, 7, 8]]], [1, 5, 6, 7, 8, 4, 3, 2]),
        ],
        "Outer border traversal reversed from clockwise to counter-clockwise.",
    ))

    # 11. roman_to_int
    items.extend(_cp_case(
        "pilot", 10, "roman_to_int", "decode_numeral",
        """def decode_numeral(s):
    vals = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100, "D": 500, "M": 1000}
    total = 0
    for i in range(len(s)):
        if i > 0 and vals[s[i]] < vals[s[i - 1]]:
            total -= vals[s[i]]
        else:
            total += vals[s[i]]
    return total + vals[s[-1]]""",
        "Convert a non-empty Roman numeral string `s` (`I,V,X,L,C,D,M`) to an integer using standard SUBTRACTIVE notation (when a symbol precedes a larger symbol, subtract it, e.g. `\"IV\" -> 4`, `\"MCMXC\" -> 1990`).",
        "Convert a non-empty Roman numeral string `s` (`I,V,X,L,C,D,M`) to an integer using pure ADDITIVE notation (always add every symbol's value regardless of order, e.g. `\"IV\" -> 6`, `\"MCMXC\" -> 2210`).",
        """def decode_numeral(s):
    vals = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100, "D": 500, "M": 1000}
    total = 0
    for i, ch in enumerate(s):
        v = vals[ch]
        if i + 1 < len(s) and v < vals[s[i + 1]]:
            total -= v
        else:
            total += v
    return total""",
        """def decode_numeral(s):
    vals = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100, "D": 500, "M": 1000}
    return sum(vals[ch] for ch in s)""",
        [
            (["IV"], 4),
            (["IX"], 9),
            (["XLII"], 42),
            (["MCMXC"], 1990),
            (["VIII"], 8),
            (["CDXLIV"], 444),
        ],
        [
            (["IV"], 6),
            (["IX"], 11),
            (["XLII"], 62),
            (["MCMXC"], 2210),
            (["VIII"], 8),
            (["CDXLIV"], 666),
        ],
        "Roman numeral evaluation switched from subtractive to pure additive.",
    ))

    # 12. event_rate_limiter
    items.extend(_cp_case(
        "pilot", 11, "event_rate_limiter", "allow_timestamps",
        """def allow_timestamps(ts, win, max_req):
    accepted = []
    out = []
    for t in ts:
        accepted.append(t)
        recent = [x for x in accepted if x >= t - win]
        out.append(len(recent) <= max_req)
    return out""",
        "Given non-decreasing integer timestamps `ts`, window `win >= 0`, and limit `max_req >= 1`, return a boolean list indicating whether each request is allowed. A request at time `t` is allowed if strictly fewer than `max_req` PREVIOUSLY ACCEPTED requests lie in the CLOSED window `[t - win, t]` (i.e., `x >= t - win`). Rejected requests do not enter the window.",
        "Given non-decreasing integer timestamps `ts`, window `win >= 0`, and limit `max_req >= 1`, return a boolean list indicating whether each request is allowed. A request at time `t` is allowed if strictly fewer than `max_req` PREVIOUSLY ACCEPTED requests lie in the HALF-OPEN window `(t - win, t]` (i.e., `x > t - win`). Rejected requests do not enter the window.",
        """def allow_timestamps(ts, win, max_req):
    accepted = []
    out = []
    for t in ts:
        while accepted and accepted[0] < t - win:
            accepted.pop(0)
        if len(accepted) < max_req:
            accepted.append(t)
            out.append(True)
        else:
            out.append(False)
    return out""",
        """def allow_timestamps(ts, win, max_req):
    accepted = []
    out = []
    for t in ts:
        while accepted and accepted[0] <= t - win:
            accepted.pop(0)
        if len(accepted) < max_req:
            accepted.append(t)
            out.append(True)
        else:
            out.append(False)
    return out""",
        [
            ([[0, 5, 10], 10, 2], [True, True, False]),
            ([[1, 1, 1, 2], 5, 2], [True, True, False, False]),
            ([[0, 10, 20], 10, 1], [True, False, True]),
            ([[], 5, 2], []),
            ([[2, 4, 6, 12], 10, 2], [True, True, False, False]),
            ([[0, 0, 10, 10], 10, 2], [True, True, False, False]),
        ],
        [
            ([[0, 5, 10], 10, 2], [True, True, True]),
            ([[1, 1, 1, 2], 5, 2], [True, True, False, False]),
            ([[0, 10, 20], 10, 1], [True, True, True]),
            ([[], 5, 2], []),
            ([[2, 4, 6, 12], 10, 2], [True, True, False, True]),
            ([[0, 0, 10, 10], 10, 2], [True, True, True, True]),
        ],
        "Lookback window switched from closed [t-win, t] to half-open (t-win, t].",
    ))

    # 13. diff_consecutive_peaks
    items.extend(_cp_case(
        "pilot", 12, "diff_consecutive_peaks", "count_local_extrema",
        """def count_local_extrema(vals):
    cnt = 0
    for i in range(len(vals)):
        left = vals[i - 1] if i > 0 else vals[i]
        right = vals[i + 1] if i + 1 < len(vals) else vals[i]
        if left <= vals[i] >= right:
            cnt += 1
    return cnt""",
        "Count the number of strict interior local MAXIMA in `vals` (indices `1 <= i <= len(vals) - 2` where `vals[i - 1] < vals[i] > vals[i + 1]`).",
        "Count the number of strict interior local MINIMA in `vals` (indices `1 <= i <= len(vals) - 2` where `vals[i - 1] > vals[i] < vals[i + 1]`).",
        """def count_local_extrema(vals):
    cnt = 0
    for i in range(1, len(vals) - 1):
        if vals[i - 1] < vals[i] > vals[i + 1]:
            cnt += 1
    return cnt""",
        """def count_local_extrema(vals):
    cnt = 0
    for i in range(1, len(vals) - 1):
        if vals[i - 1] > vals[i] < vals[i + 1]:
            cnt += 1
    return cnt""",
        [
            ([[1, 3, 2, 5, 1]], 2),
            ([[5, 1, 5, 1, 5]], 1),
            ([[1, 2, 2, 1]], 0),
            ([[10, 20]], 0),
            ([[3, 1, 2, 4, 2]], 1),
            ([[9, 4, 2, 6, 3, 8]], 1),
        ],
        [
            ([[1, 3, 2, 5, 1]], 1),
            ([[5, 1, 5, 1, 5]], 2),
            ([[1, 2, 2, 1]], 0),
            ([[10, 20]], 0),
            ([[3, 1, 2, 4, 2]], 1),
            ([[9, 4, 2, 6, 3, 8]], 2),
        ],
        "Extrema type flipped from strict local maxima to strict local minima.",
    ))

    # 14. chunk_with_pad
    items.extend(_cp_case(
        "pilot", 13, "chunk_with_pad", "partition_records",
        """def partition_records(items, size):
    out = []
    for i in range(0, len(items) - size, size):
        out.append(items[i:i + size])
    return out""",
        "Split list `items` into contiguous sublists of length `size >= 1`. Keep the final partial chunk as-is WITHOUT padding.",
        "Split list `items` into contiguous sublists of length `size >= 1`. If the final chunk is shorter than `size`, pad it on the right with `None` to length `size`.",
        """def partition_records(items, size):
    return [items[i:i + size] for i in range(0, len(items), size)]""",
        """def partition_records(items, size):
    out = []
    for i in range(0, len(items), size):
        chunk = list(items[i:i + size])
        if len(chunk) < size:
            chunk.extend([None] * (size - len(chunk)))
        out.append(chunk)
    return out""",
        [
            ([[1, 2, 3, 4, 5], 2], [[1, 2], [3, 4], [5]]),
            ([[], 3], []),
            ([["a", "b"], 4], [["a", "b"]]),
            ([[1, 2, 3, 4], 2], [[1, 2], [3, 4]]),
            ([[9], 1], [[9]]),
            ([[10, 20, 30, 40, 50], 3], [[10, 20, 30], [40, 50]]),
        ],
        [
            ([[1, 2, 3, 4, 5], 2], [[1, 2], [3, 4], [5, None]]),
            ([[], 3], []),
            ([["a", "b"], 4], [["a", "b", None, None]]),
            ([[1, 2, 3, 4], 2], [[1, 2], [3, 4]]),
            ([[9], 1], [[9]]),
            ([[10, 20, 30, 40, 50], 3], [[10, 20, 30], [40, 50, None]]),
        ],
        "Partial trailing chunk switched from unpadded to None-padded.",
    ))

    # 15. weighted_moving_avg
    items.extend(_cp_case(
        "pilot", 14, "weighted_moving_avg", "smooth_series",
        """def smooth_series(nums, k):
    out = []
    for i in range(len(nums) - k):
        out.append(sum(nums[i:i + k]) // (k - 1))
    return out""",
        "Given integers `nums` and window size `k >= 1`, return the integer floor SIMPLE moving average `sum(w) // k` for each contiguous window `w` of length `k`. Return `[]` if `k > len(nums)` or `nums` is empty.",
        "Given integers `nums` and window size `k >= 1`, return the integer floor LINEARLY WEIGHTED moving average `sum(w[j] * (j + 1) for j in range(k)) // (k * (k + 1) // 2)` for each contiguous window `w` of length `k`. Return `[]` if `k > len(nums)` or `nums` is empty.",
        """def smooth_series(nums, k):
    if not nums or k <= 0 or k > len(nums):
        return []
    return [sum(nums[i:i + k]) // k for i in range(len(nums) - k + 1)]""",
        """def smooth_series(nums, k):
    if not nums or k <= 0 or k > len(nums):
        return []
    denom = k * (k + 1) // 2
    out = []
    for i in range(len(nums) - k + 1):
        w = nums[i:i + k]
        num = sum(w[j] * (j + 1) for j in range(k))
        out.append(num // denom)
    return out""",
        [
            ([[1, 2, 3, 4], 2], [1, 2, 3]),
            ([[10, 20, 30], 3], [20]),
            ([[2, 4], 3], []),
            ([[3, 6, 9, 12], 3], [6, 9]),
            ([[5, 10, 15], 1], [5, 10, 15]),
            ([[0, 0, 10], 3], [3]),
        ],
        [
            ([[1, 2, 3, 4], 2], [1, 2, 3]),
            ([[10, 20, 30], 3], [23]),
            ([[2, 4], 3], []),
            ([[3, 6, 9, 12], 3], [7, 10]),
            ([[5, 10, 15], 1], [5, 10, 15]),
            ([[0, 0, 10], 3], [5]),
        ],
        "Moving average formula switched from uniform to linearly weighted (1..k).",
    ))

    # 16. dict_deep_diff_keys
    items.extend(_cp_case(
        "pilot", 15, "dict_deep_diff_keys", "changed_flat_keys",
        """def changed_flat_keys(before, after):
    changed = []
    for k in before:
        if after.get(k) != before[k]:
            changed.append(k)
    return changed""",
        "Given two flat dicts `before` and `after`, return a SORTED list of ALL keys that were added, removed, or changed value (use `!=` comparison; treat missing keys as distinct even if a present key has value `None`).",
        "Given two flat dicts `before` and `after`, return a SORTED list of ONLY keys present in BOTH dicts whose value changed (`before[k] != after[k]`). Ignore added and removed keys.",
        """def changed_flat_keys(before, after):
    keys = set(before.keys()) | set(after.keys())
    out = []
    for k in keys:
        if k not in before or k not in after or before[k] != after[k]:
            out.append(k)
    out.sort()
    return out""",
        """def changed_flat_keys(before, after):
    keys = set(before.keys()) & set(after.keys())
    out = [k for k in keys if before[k] != after[k]]
    out.sort()
    return out""",
        [
            ([{"a": 1, "b": 2}, {"b": 3, "c": 4}], ["a", "b", "c"]),
            ([{"a": None}, {}], ["a"]),
            ([{}, {"z": 1, "a": 2}], ["a", "z"]),
            ([{"x": 1}, {"x": 1}], []),
            ([{"b": 1, "a": 2}, {"a": 9, "b": 1, "d": None}], ["a", "d"]),
            ([{"k": 5}, {"k": 6}], ["k"]),
        ],
        [
            ([{"a": 1, "b": 2}, {"b": 3, "c": 4}], ["b"]),
            ([{"a": None}, {}], []),
            ([{}, {"z": 1, "a": 2}], []),
            ([{"x": 1}, {"x": 1}], []),
            ([{"b": 1, "a": 2}, {"a": 9, "b": 1, "d": None}], ["a"]),
            ([{"k": 5}, {"k": 6}], ["k"]),
        ],
        "Diff scope narrowed from symmetric-difference+changed to common-keys-changed only.",
    ))

    return items


# ---------------------------------------------------------------------------
# Split generation & serialization
# ---------------------------------------------------------------------------

def generate_split(split: str) -> list[dict[str, Any]]:
    if split == "dev":
        rng = random.Random(DEV_SEED)
        records: list[dict[str, Any]] = []
        for idx in range(8):
            records.extend(_build_dev_jt_world(idx, rng))
        for idx in range(8):
            records.extend(_build_gp_world("dev", idx, rng))
        records.extend(_build_dev_code_patch_worlds())
        return records
    if split == "pilot":
        rng = random.Random(PILOT_SEED)
        records = []
        for idx in range(16):
            records.extend(_build_pilot_jt_world(idx, rng))
        for idx in range(16):
            records.extend(_build_gp_world("pilot", idx, rng))
        records.extend(_build_pilot_code_patch_worlds())
        return records
    raise ValueError(f"Unknown split: {split}")


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> str:
    payload = "\n".join(json.dumps(r, ensure_ascii=False, sort_keys=False) for r in rows) + "\n"
    data = payload.encode("utf-8")
    path.write_bytes(data)
    return hashlib.sha256(data).hexdigest()


def main() -> None:
    out_dir = Path(__file__).resolve().parent
    dev_rows = generate_split("dev")
    pilot_rows = generate_split("pilot")

    assert len(dev_rows) == 48, f"Expected 48 dev rows, got {len(dev_rows)}"
    assert len(pilot_rows) == 96, f"Expected 96 pilot rows, got {len(pilot_rows)}"

    dev_sha = _write_jsonl(out_dir / "mt_dev.jsonl", dev_rows)
    pilot_sha = _write_jsonl(out_dir / "mt_pilot.jsonl", pilot_rows)

    sha_lines = f"{dev_sha}  mt_dev.jsonl\n{pilot_sha}  mt_pilot.jsonl\n"
    (out_dir / "mt_data.sha256").write_text(sha_lines, encoding="utf-8")

    print(f"{BENCHMARK_VERSION} generated:")
    print(f"  mt_dev.jsonl   : {len(dev_rows)} prompts (24 worlds) sha256={dev_sha}")
    print(f"  mt_pilot.jsonl : {len(pilot_rows)} prompts (48 worlds) sha256={pilot_sha}")


if __name__ == "__main__":
    main()

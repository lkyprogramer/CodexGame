"""Recompute TALA cache accounting and printed score averages from pinned originals."""
from __future__ import annotations as annotation_feature

import ast
import json
import re
import runpy
import struct
import sys
from decimal import Decimal
from pathlib import Path
from statistics import mean


def run_functions(path, namespace, names):
    """Execute the upstream pure functions without importing the PyTorch package."""
    tree = ast.parse(path.read_text(), filename=str(path))
    functions = [node for node in tree.body if isinstance(node, ast.FunctionDef)
                 and node.name in names]
    assert {node.name for node in functions} == set(names)
    code = compile(ast.Module(body=functions, type_ignores=[]), str(path), "exec",
                   flags=annotation_feature.compiler_flag)
    exec(code, namespace)


def read_tex_rows(path, names, columns):
    rows = {}
    for line in path.read_text().splitlines():
        cells = [part.strip().rstrip(chr(92)).strip() for part in line.split("&")]
        if cells[0] in names:
            cells = [re.sub(r"\\(?:textbf|underline)\{([^{}]+)\}", r"\1", c)
                     for c in cells]
            assert cells[0] not in rows
            rows[cells[0]] = {name: Decimal(cells[offset])
                              for name, offset in columns.items()}
    assert set(rows) == names
    return rows


def bf16(value):
    """Round this binary32 value to BF16, ties to even, and widen back to binary32."""
    bits = struct.unpack(">I", struct.pack(">f", value))[0]
    bits += 0x7FFF + ((bits >> 16) & 1)
    return struct.unpack(">f", struct.pack(">I", bits & 0xFFFF0000))[0]


def main(repo, tex_root):
    namespace = {
        "TALAConfig": runpy.run_path(str(repo / "tala/config.py"))["TALAConfig"],
        "BaselineConfig": runpy.run_path(str(repo / "tala/baseline_config.py"))["BaselineConfig"],
    }
    run_functions(repo / "tala/paper_config.py", namespace,
                  ("_loop_contract", "_loop_common", "load_loop_paper_config"))
    run_functions(repo / "tala/accounting/resources.py", namespace, ("logical_kv_bytes",))
    configs = repo / "configs/paper/fixed_depth/resolved"
    arms = ("vanilla_lt", "lt_mla", "lt_mla_wide", "lpt_mla", "tala", "lpt_mla_swa", "tala_swa")
    paper_names = ("vanilla-LT", "LT-MLA", "LT-MLA (wide)", "LPT-MLA", "TALA", "LPT-MLA+SWA", "TALA+SWA")
    tables = tex_root / "tables"
    table6 = read_tex_rows(tables / "nov28_fixed_resources.tex", set(paper_names),
                          {"params_m": 1, "flops_ef": 2, "kv_bytes_per_token_per_layer": 3,
                           "nll": 4, "language_avg": 5, "niah_avg": 6})
    table7 = read_tex_rows(tables / "rev10_fixed_tasks_cs.tex", set(paper_names),
                          {key: i for i, key in enumerate(
                              ("L-O", "L-S", "HS", "PIQA", "WG", "A-E", "A-C", "SciQ", "MMLU"), 1)})
    table8 = read_tex_rows(tables / "rev10_fixed_tasks_niah.tex", set(paper_names),
                          {key: i for i, key in enumerate(
                              ("S1", "S2", "S3", "MK1", "MV", "MQ"), 1)})
    result = {}
    vanilla = None
    vanilla_ef = None
    context_lengths = [64, 4096, 32768, 65536, 131072, 262144]
    for arm, name in zip(arms, paper_names):
        raw = json.loads((configs / f"{arm}_l18_20b.json").read_text())
        cfg = namespace["load_loop_paper_config"](raw)
        science = raw["science"]
        endpoint, = science["endpoints"]
        flop_count = science["canonical_FLOPs_per_position"] * endpoint["processed_positions"]
        if "actual_C" in endpoint:
            assert abs(flop_count / endpoint["actual_C"] - 1) < 1e-12
        kv, per_layer = namespace["logical_kv_bytes"](cfg, context_length=4096)
        row = table6[name]
        assert abs(per_layer - float(row["kv_bytes_per_token_per_layer"])) < 0.0006
        assert abs(flop_count / 1e18 - float(row["flops_ef"])) < 0.0006
        # The published averages use full precision. Displayed task results can round twice.
        assert abs(mean(table7[name].values()) - row["language_avg"]) <= Decimal("0.01")
        assert abs(mean(table8[name].values()) - row["niah_avg"]) <= Decimal("0.01")
        if arm == "vanilla_lt":
            vanilla = kv
            vanilla_ef = flop_count / 1e18
        result[name] = {
            "table6_rounded": {key: float(value) for key, value in row.items()},
            "table7_task_scores_percent": {key: float(value) for key, value in table7[name].items()},
            "table8_task_scores_percent": {key: float(value) for key, value in table8[name].items()},
            "language_macro_average_from_printed_rows_percent": float(mean(table7[name].values())),
            "niah_macro_average_from_printed_rows_percent": float(mean(table8[name].values())),
            "bytes_per_model_token_by_context": {
                str(length): namespace["logical_kv_bytes"](cfg, context_length=length)[0]
                for length in context_lengths
            },
            "compression_vs_vanilla_lt_at_4096": vanilla / kv,
            "capacity_at_8_gib_tokens": int(8 * 2**30 // kv) if not cfg.local_window else None,
            "training_flops": flop_count,
            "fixed_token_training_flops_reduction_vs_vanilla_percent": (1 - flop_count / 1e18 / vanilla_ef) * 100,
            "processed_positions": endpoint["processed_positions"],
        }
    small_config_paths = (
        "sharing_span/resolved/g01_tala_b448_s112.json",
        "sharing_span/resolved/g12_tala_b448_s112.json",
        "recursion_depth/resolved/r02_tala_b384_s096.json",
        "recursion_depth/resolved/r08_lt_mla_q096.json",
        "kv_compression/resolved/c36_tala_b128_s032.json",
        "kv_compression/resolved/c06_lt_mla_q224.json",
    )
    small = {}
    for name in small_config_paths:
        raw = json.loads((configs.parent.parent / name).read_text())
        cfg = namespace["load_loop_paper_config"](raw)
        endpoint, = raw["endpoints"]
        small[name] = {
            "bytes_per_model_token": namespace["logical_kv_bytes"](cfg)[0],
            "training_flops": raw["canonical_FLOPs_per_position"] * endpoint["processed_positions"],
            "processed_positions": endpoint["processed_positions"],
        }
    anchor = 1.0
    target = 2**-10
    residual = bf16(target - anchor)
    restored = bf16(anchor + residual)
    assert restored != target

    # All of these count bytes for four K/V vectors per layer pair and per position.
    heads = 8
    head_dim = 128
    core_layers = 2
    kv_vectors = 2
    passes = 3
    fp8_head_scale_bytes = 4
    core_fp8_bytes = core_layers * passes * kv_vectors * heads * (head_dim + fp8_head_scale_bytes)
    core_f16_bytes = core_layers * passes * kv_vectors * heads * head_dim * 2
    output = {
        "fixed_depth_table_6": result,
        "small_model_config_recompute": small,
        "inkling_a1_r3_core_global": {
            "heads": heads, "head_dim": head_dim, "core_global_physical_layers": core_layers,
            "kv_vectors": kv_vectors, "passes": passes,
            "f16_bytes_per_token": core_f16_bytes,
            "kv8_bytes_per_token_including_head_scales": core_fp8_bytes,
            "kv8_payload_bytes_per_token": core_layers * kv_vectors * heads * head_dim * 3,
            "bf16_plus_two_int8_payload_bytes_per_token": core_layers * kv_vectors * heads * head_dim * 4,
            "bf16_plus_two_int4_payload_bytes_per_token": core_layers * kv_vectors * heads * head_dim * 3,
        },
        "bf16_delta_counterexample": {
            "anchor": anchor, "original": target, "exact_delta": target - anchor,
            "saved_bf16_delta": residual, "restored_bf16": restored,
        },
    }
    print(json.dumps(output, indent=2))


if __name__ == "__main__":
    main(*(Path(arg).resolve() for arg in sys.argv[1:]))

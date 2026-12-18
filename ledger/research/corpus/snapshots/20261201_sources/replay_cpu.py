"""Replay public CSV totals, Proofline counterexamples and optional local T60 R01 counts.

Run with the pinned Proofline checkout's Python dependencies. Prints aggregate JSON only.
"""
import argparse
import csv
import json
import math
import struct
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

CORPUS = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(CORPUS / "repos/kongtou20070406__proofline"))
from proofline.devices import GPU_PRESETS
from proofline.llm_moe import _ggml_tensor_payload_bytes, analyze_gguf_generation
from proofline.recurrent_and_gap import attribute_from_profiler_trace


def gguf_string(value):
    data = value.encode()
    return struct.pack("<Q", len(data)) + data


def write_header(path, passes):
    arch = "inkling2_loop"
    fields = {"general.architecture": (8, gguf_string(arch))}
    for name, value in {
        "block_count": 24, "embedding_length": 2304, "expert_count": 128, "expert_used_count": 8,
        "attention.head_count": 24, "attention.head_count_kv": 8, "attention.key_length": 128,
        "attention.value_length": 128, "context_length": 131072, "attention.sliding_window": 1024,
        "loop.start": 6, "loop.end": 18, "loop.count": passes,
    }.items():
        fields[f"{arch}.{name}"] = (4, struct.pack("<I", value))
    local = bytes(i not in (5, 11, 17, 23) for i in range(24))
    fields[f"{arch}.attention.sliding_window_pattern"] = (9, struct.pack("<IQ", 7, 24) + local)
    body = b"".join(gguf_string(k) + struct.pack("<I", typ) + val for k, (typ, val) in fields.items())
    # A minimal F16 tensor keeps the metadata-alone probe readable by the native scanner.
    tensor = gguf_string("probe.weight") + struct.pack("<IQIQ", 1, 1, 1, 0)
    header = b"GGUF" + struct.pack("<IQQ", 3, 1, len(fields)) + body + tensor
    path.write_bytes(header + bytes(-len(header) % 32) + bytes(2))


def proofline_cases(tmp):
    device = GPU_PRESETS["rtx4090"]
    out = {"supports_fp4": device.supports_fp4, "fp4_proxy_flops_s": device.peak_flops("fp4"),
           "type40_64_values_proofline_bytes": _ggml_tensor_payload_bytes([64], 40),
           "type40_64_values_astral_bytes": 36}
    for passes in (1, 3):
        path = tmp / f"r{passes}.gguf"
        write_header(path, passes)
        got = analyze_gguf_generation(path, gpu=device, context_capacity=131072, kv_dtype="f16")
        full = 4 + 2 * (passes - 1)
        local = 20 + 10 * (passes - 1)
        out[f"r{passes}"] = {"reported_full_layers": got["model_info"]["n_full_attn_layers"],
                             "reported_kv_GiB": got["vram_kv_allocated_GiB"],
                             "expected_global_slots": full, "expected_swa_slots": local,
                             "layout_kv_GiB": (full * 131072 + local * 3072) * 2 * 8 * 128 * 2 / 2**30}
    def event(name, cat, start, dur):
        return dict(name=name, cat=cat, ts=start, dur=dur, ph="X")
    step = event("ProfilerStep#0", "user_annotation", 0, 10)
    for name, events in {
        "in_window": [step, event("k", "kernel", 2, 4)],
        "outside_window": [step, event("k", "kernel", 20, 8)],
        "unknown": [event("k", "unrecognized", 2, 4)],
    }.items():
        path = tmp / f"{name}.json"
        path.write_text(json.dumps({"traceEvents": events}))
        got = attribute_from_profiler_trace(path, gpu=device)
        out[name] = {key: got[key] for key in ("T_wall_measured_us", "T_gpu_busy_us")}
    return out


def csv_counts():
    base = CORPUS / "repos/professorpalmer__kintsugi-method/data/habits"
    out = {}
    for file, group, fields in (
        ("inkling-serving-units.csv", "arm", ("drop_no_code", "return_no_code", "returned_code_runs", "returned_code_shows_output")),
        ("inkling-serving-runs.csv", "mode", ("pass", "dead_turns", "first_reply_dead")),
        ("inkling-bfcl-entries.csv", "arm", ("pass",)),
        ("inkling-tools-units.csv", "arm", ("tool_call", "fenced_block")),
    ):
        counts = defaultdict(Counter)
        with (base / file).open() as src:
            for row in csv.DictReader(src):
                totals = counts[row[group]]
                totals["rows"] += 1
                for key in fields:
                    totals[key] += int(row[key] or 0)
        out[file] = counts
    return out


def r01_counts(root):
    out = {}
    for arm in ("base", "cand"):
        tools = Counter()
        for path in sorted((root / arm).glob("*/*.request.json")):
            names = [f["function"]["name"] for f in json.loads(path.read_bytes()).get("tools", [])]
            tools[",".join(names)] += 1
        finishes = Counter()
        for path in sorted((root / arm).glob("*/http.jsonl")):
            rows = [json.loads(line) for line in path.read_text().splitlines()]
            key = tuple((r["finish_reason"], r["usage"]["completion_tokens"]) for r in rows)
            if len(key) == 3 and key[0][0] == key[1][0] == "tool_calls" and key[2] == ("length", 1024):
                finishes["two_calls_then_length_1024"] += 1
            finishes["tasks"] += 1
        out[arm] = {"tool_lists": tools, "trajectory": finishes}
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--r01", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        result = {"proofline": proofline_cases(Path(tmp)), "kintsugi": csv_counts()}
    result["analytic_examples"] = {
        "global_kv_payload_saving_GiB_at_204800": 2 * 8 * 8 * (132 - 72) * 204800 / 2**30,
        "logit0_sink0_real_weight": 0.5, "logit_minus1_sink0_real_weight": 1 / (1 + math.exp(1)),
        "shared_gumbel_match": 1/5 + 1/5 + 1/7, "maximal_coupling_match": 0.6,
    }
    if args.r01:
        result["r01"] = r01_counts(args.r01)
    print(json.dumps(result, indent=2, sort_keys=True))

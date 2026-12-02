"""CPU-only Proofline v1.3 identity control. The two synthetic weight sets are distinct."""
import json
import sys
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "repos/kongtou20070406__proofline"))
from proofline import ConcurrentWorkloadSpec, GPU_PRESETS, analyze_concurrent_workloads

gib = 2**30
first = ConcurrentWorkloadSpec(name="served-model", phase="forward",
                               peak_vram_bytes=18 * gib, shared_static_vram_bytes=16 * gib,
                               T_crit_solo_s=0.1)
results = {}
for label, second_name in (("same_display_name", first.name), ("distinct_asset_names", "model-B")):
    report = analyze_concurrent_workloads([first, replace(first, name=second_name)],
                                          gpu=GPU_PRESETS["rtx4090"], mode="shared_process_packed")
    results[label] = {k: v for k, v in report.items() if "vram" in k.lower()}
print(json.dumps({"two_distinct_weight_allocations_GiB": 36, "reported": results}, indent=2))

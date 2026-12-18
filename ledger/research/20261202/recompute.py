"""CPU recomputation for research/20261202/review.md. Python stdlib; run from the Lab root."""
import csv
import json
import re
import statistics

def prefill():
    ms = {}
    for line in open("tools/t53/results/prefill.txt"):
        m = re.match(r"cur (\d+) \d+ prefill \d+ tokens: ([\d.]+) ms", line)
        if m:
            ms.setdefault(int(m.group(1)), []).append(float(m.group(2)))
    med = {n: statistics.median(v) for n, v in ms.items()}
    chunk = 2048
    base = med[2048]  # one chunk at context 0..2047
    out = {"median_ms": med}
    for n in (32768, 130944):
        chunks = -(-n // chunk)
        mean_chunk = med[n] / chunks
        extra = mean_chunk - base
        ctx = n / 2 + chunk / 2  # mean key count of a chunk
        # 8 global visits x 24 query heads x (QK + PV) x 2 flops x 2048 rows x 128 dims x keys
        flops = 8 * 24 * 2 * 2 * chunk * 128 * ctx
        out[str(n)] = {"chunks": chunks, "mean_chunk_ms": round(mean_chunk, 1), "growth_ms": round(extra, 1),
                       "growth_share": round(extra / mean_chunk, 3), "global_attn_tflops_if_growth_is_attn": round(flops / (extra / 1e3) / 1e12, 1)}
    g = out["130944"]["growth_ms"] / (130944 / 2 + chunk / 2)
    ctx200 = 204800 / 2 + chunk / 2
    mc200 = base + g * ctx200
    out["204800_linear_f16_equivalent"] = {"mean_chunk_ms": round(mc200, 1), "growth_share": round(g * ctx200 / mc200, 3)}
    for n, speed in ((130944, 1.4), (130944, 2.0)):
        e = out[str(n)]
        out[f"{n}_attn_x{speed}"] = round(-(e["growth_ms"] * (1 - 1 / speed)) / e["mean_chunk_ms"], 3)
    return out

def diffusion():
    line = next(l for l in open("tools/t55/results/20261202T094837Z-w/summary.txt") if l.startswith("short df2"))
    plain = float(re.search(r"plain ([\d.]+) ms/tok", line).group(1))
    c = [float(x) for x in re.search(r"c\(k\) ([\d. ]+);", line).group(1).split()]
    burst = float(re.search(r"burst ([\d.]+) tok/s", line).group(1))
    per_tok = 1e3 / burst
    lo = c[6] - (c[0] - plain)  # 8-row forward without the draft, if a 2-row verify costs at least a plain step
    hi = c[6]
    experts = {b: round(128 * (1 - (15 / 16) ** b), 1) for b in (4, 8, 16, 32, 128)}
    return {"plain_ms": plain, "c7_ms": hi, "burst_ms_per_token": round(per_tok, 3),
            "eight_row_forward_ms": [round(lo, 2), hi], "tpf_needed_to_match_burst": [round(lo / per_tok, 2), round(hi / per_tok, 2)],
            "dicalm_reported_tpf_range": [1.17, 2.25], "expected_experts_per_visit_uniform_top8": experts}

def small_kernels():
    rows = list(csv.DictReader(open("tools/k25/results/e2e_20261202T043439Z/ns_1024_off_cuda_gpu_kern_sum.csv")))
    total = sum(float(r["Total Time (ns)"]) for r in rows)
    pat = re.compile(r"norm|attnres|attn_res|cross|ctrl|controller|rms|_mix", re.I)
    sel = [r for r in rows if pat.search(r["Name"])]
    return {"scope": "1K run: prefill plus 63 plain decode steps, all kernels", "kernels": sorted(r["Name"] for r in sel),
            "share_of_gpu_time": round(sum(float(r["Total Time (ns)"]) for r in sel) / total, 3),
            "instances": sum(int(r["Instances"]) for r in sel)}

print(json.dumps({"prefill": prefill(), "diffusion": diffusion(), "small_kernels": small_kernels()}, indent=1, sort_keys=True))

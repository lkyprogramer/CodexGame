#!/usr/bin/env python3
"""Bandwidth floors, sample sizes and the wall-clock projection for Muse Glimmer 1.5 on a 4090 (v3.0.480).

Usage: python3 -I glimmer_projection.py
Reads results/q4_pa_20261216/r3 (Qwen4, sampled, 39 pi tasks) next to this file. Every Glimmer speed below is an
assumption taken from public numbers, not a measurement on our card.
"""
import collections
import csv
import math
import re
import statistics
from pathlib import Path

R3 = Path(__file__).resolve().parent / "results" / "q4_pa_20261216" / "r3"
BW = 945.9  # GB/s, the bandwidth used by the Qwen4 floors
PARAMS, EMBED = 27.8548, 1.3448  # billions; the token embedding is not read in a decode step
KV_TOKEN = 13 * 2 * 128 * 2 * 2  # bytes per token: 13 global layers, 2 KV heads, 128 values, K and V, F16
GIB = 2**30

print("== decode floor: weights read per step plus the global KV (F16)")
for name, gb in (("Q4_K", 15.673149 - 0.7565), ("INT4 g256", (PARAMS - EMBED) * 4.125 / 8)):
    for ctx in (8192, 32768, 131072, 204800):
        total = gb + ctx * KV_TOKEN / 1e9
        ms = total / BW * 1e3
        print(f"{name:10} ctx {ctx:7} read {total:6.2f} GB floor {ms:6.2f} ms {1000 / ms:5.1f} tok/s")

print("== llama.cpp on a 4090, Glimmer 1.0 Q4_K_M 14.78 GiB (hardware-corner.net)")
for ctx, pp, tg in ((4096, 2933.8, 51.15), (32768, 2063.51, 48.23), (131072, 1747.02, 40.95)):
    gb = 14.78 * GIB / 1e9 - 0.7565 + ctx * KV_TOKEN / 1e9
    print(f"ctx {ctx:7} decode at {gb / BW * tg:5.1%} of the floor; prefill {pp:.0f} tok/s = {pp * 2 * (PARAMS - EMBED) / 1e3:.0f} TOPS in the linears")
for tops in (200, 560):
    print(f"prefill cap of the linears at {tops} TOPS: {tops * 1e12 / (2 * (PARAMS - EMBED) * 1e9):.0f} tok/s")

print("== VRAM, GiB")
for ctx in (32768, 131072, 204800, 262144):
    parts = (15686273120 / GIB, 1883987232 / GIB, ctx * KV_TOKEN / GIB, 39 * 1024 * 2560 / GIB, 5 * 4096 * 2560 / GIB)
    print(f"ctx {ctx:7} weights {parts[0]:.2f} draft {parts[1]:.2f} global KV {parts[2]:.2f} SWA KV {parts[3]:.2f} draft KV {parts[4]:.2f} sum {sum(parts):.2f}")

print("== sample sizes (two-sided 5%, power 80%)")
walls = collections.defaultdict(list)
for line in (R3 / "tasks.txt").read_text().splitlines():
    m = re.match(r"(\w+\.\d)\.r\d rc=0 wall=([\d.]+)", line)
    if m:
        walls[m[1]].append(float(m[2]))
sd = math.sqrt(statistics.mean(statistics.variance([math.log(x) for x in v]) for v in walls.values()))
print(f"{len(walls)} tasks x 3 runs: sd of ln(wall) within a task {sd:.3f}")
for eff in (0.15, 0.25, 0.40):
    print(f"wall -{eff:.0%}: {math.ceil(2.8**2 * 2 * sd**2 / math.log(1 - eff) ** 2)} pairs")
for diff, disc in ((0.10, 0.2), (0.10, 0.3), (0.20, 0.3), (0.30, 0.4)):
    n = (1.96 * math.sqrt(disc) + 0.84 * math.sqrt(disc - diff * diff)) ** 2 / diff**2
    print(f"success +{diff:.0%} with {disc:.0%} discordant pairs: {math.ceil(n)} pairs")

print("== the r3 tasks at assumed Glimmer speeds")
groups = collections.defaultdict(lambda: [0, 0, 0, 0.0, 0.0])  # requests, computed, output, engine s, wall s
for row in csv.DictReader((R3 / "requests.csv").open()):
    for key in (row["task"].split(".")[0], "all"):
        g = groups[key]
        g[0] += 1
        g[1] += int(row["computed"])
        g[2] += int(row["out"])
        g[3] += (float(row["prefill_ms"]) + float(row["decode_ms"])) / 1e3
for key, values in walls.items():
    groups[key.split(".")[0]][4] += sum(values)
    groups["all"][4] += sum(values)
for key, (n, new, out, engine, wall) in groups.items():
    print(f"{key}: {n} requests, {new} new prompt tokens, {out} output tokens, wall {wall:.1f} s, outside the engine {wall - engine:.1f} s")
    for name, pp, tg in (("llama.cpp, draft at 100 tok/s", 2000, 100), ("llama.cpp, draft at 160 tok/s", 2000, 160), ("native target", 5000, 220)):
        same = new / pp + out / tg + wall - engine
        print(f"  {name:30} same tokens {same:7.1f} s = {same / wall:.2f}x; ties when all work shrinks to {wall / same:.2f}")

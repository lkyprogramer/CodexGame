"""Recompute cross-project byte budgets and workload ceilings. Run from the Lab root."""
from pathlib import Path
import re

GIB = 2**30
MIB = 2**20
POSITIONS = 204800
HEADS = 8
GLOBAL_SLOTS = 8
REPEATED_LAYERS = 2

# K or V bytes per KV head and position. Both 4-bit formats here use 72 bytes per role.
kv8 = 128 + 4
packed = 64 + 8
def global_gib(k_bytes, v_bytes):
    return POSITIONS * GLOBAL_SLOTS * HEADS * (k_bytes + v_bytes) / GIB

print("200 Ki positions, 8 global slots only (GiB)")
print(f"KV8             {global_gib(kv8, kv8):.6f}")
print(f"K4 V8           {global_gib(packed, kv8):.6f}")
print(f"K4 V4           {global_gib(packed, packed):.6f}")

# For physical layers 11 and 17, retain an F16 anchor, encode two residuals.
# Keep global layers 5/23 and SWA untouched. Apply the alternative to both K and V.
old_three_rows = 3 * kv8
anchor_plus_residuals = 2 * 128 + 2 * packed
extra = (anchor_plus_residuals - old_three_rows) * 2 * REPEATED_LAYERS * HEADS * POSITIONS
print(f"Three copies per head/role: KV8 {old_three_rows} B, F16 + two 72 B rows {anchor_plus_residuals} B")
print(f"F16 anchor change to global payload: {extra / MIB:+.3f} MiB")
assert extra == 25 * MIB

# Budget the bytes of new 16-row host blocks, not all resident blocks, on a sparse step.
block_bytes = GLOBAL_SLOTS * HEADS * 16 * (2 * kv8)
print(f"One 16-position KV8 miss per slot/head: {block_bytes / 1024:.1f} KiB to transfer")
rows = Path("tools/t53/results/matrix.txt").read_text().splitlines()
plain_row, = [row for row in rows if row.startswith("cur plain 204800 1 ")]
timing = re.search(r"prompt 204800 tok in ([\d.]+) s; decode (\d+) tok at ([\d.]+) tok/s", plain_row)
assert timing, plain_row
prefill, generated, rate = map(float, timing.groups())
decode = generated / rate
print(f"T53 run1 cold plain, decode fraction {100 * decode / (prefill + decode):.2f}%")
for arm in ("df2", "dsp"):
    row, = [r for r in rows if r.startswith(f"cur {arm} 204800 1 ")]
    timing = re.search(r"prefill 204800 tok ([\d.]+) ms; decode 255 tok in ([\d.]+) s", row)
    assert timing, row
    prefill_ms, decode = map(float, timing.groups())
    print(f"T53 run1 cold {arm}, decode fraction {100 * decode / (prefill_ms / 1000 + decode):.2f}%")

# These are published aggregate measurements, not new head/feature samples.
t28 = Path("tools/t28/results/summary.txt").read_text().split("== c32k:", 1)[0]
oracle, = [r.split() for r in t28.splitlines() if r.split()[:2] == ["0.125", "oracle"]]
print(f"T28 far-block oracle, 1/8 budget: mean missed total mass {oracle[2]}, mean output error {oracle[7]}")
t32 = Path("tools/t32/results/report.txt").read_text()
for asset in ("a1", "a4"):
    section = t32.split(f"== {asset}:", 1)[1].split("==", 1)[0]
    match = re.search(r"all pass 2: (\d+) steps in (\d+) seqs, agree ([\d.]+)", section)
    assert match, asset
    steps, sequences, agreement = match.groups()
    print(f"T32 {asset.upper()} R2/full pick agreement {agreement} ({steps} steps, {sequences} sequences)")

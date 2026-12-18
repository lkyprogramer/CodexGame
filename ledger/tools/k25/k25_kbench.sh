#!/usr/bin/env bash
# K25 step 1 kernel gates (k25_contract.json). usage: k25_kbench.sh <candidate checkout with target/release/astral>
set -u
source "$HOME/inkling-lab-v3/env.sh"
S=${1:?candidate checkout}; AST="$S/target/release/astral"; CO="$LAB/toolchains/cuda-12.8/bin/cuobjdump"
O="$LAB/runs/k25/kbench_$(date -u +%Y%m%dT%H%M%SZ)"; mkdir -p "$O"; echo "$O" > "$LAB/runs/k25/LATEST_KBENCH"
guard > "$O/guard_before.txt" 2>&1 || { echo "guard rc=3" > "$O/status.txt"; exit 3; }
{ sha256sum "$AST" "$LAB/src/astral/target/release/astral"; git -C "$S" log --oneline -1; date -u +%FT%TZ; } > "$O/identity.txt"
NEW=$(find "$S/target/release/build" -name gemv.fatbin -newer "$S/Cargo.toml" | head -1)
OLD=$(find "$LAB/scratch/k24/target/release/build" -name gemv.fatbin | head -1)
"$CO" --dump-resource-usage "$NEW" 2>&1 | grep -A1 -E "gemm_nvfp4_items1?$|gemm_nvfp4_items1?:|gemm_q8_0_items" > "$O/resources.txt"
for f in astral_gemm_nvfp4_items astral_gemm_q8_0_items; do
  "$CO" -sass -fun "$f" "$NEW" | grep -v identifier > "$O/sass_new_$f.txt"; "$CO" -sass -fun "$f" "$OLD" | grep -v identifier > "$O/sass_old_$f.txt"
  if cmp -s "$O/sass_new_$f.txt" "$O/sass_old_$f.txt" && [ -s "$O/sass_new_$f.txt" ]; then echo "sass $f identical"; else echo "sass $f DIFFERS"; fi >> "$O/status.txt"
done
"$AST" kbench nvfp4-items 2304 2304 1 200 5 > "$O/gate_up.txt" 2>&1; echo "gate_up rc=$?" >> "$O/status.txt"
"$AST" kbench nvfp4-items 2304 1152 8 200 5 > "$O/down.txt" 2>&1; echo "down rc=$?" >> "$O/status.txt"
guard > "$O/guard_after.txt" 2>&1; echo "guard rc=$?" >> "$O/status.txt"; echo DONE >> "$O/status.txt"

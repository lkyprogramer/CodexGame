#!/usr/bin/env bash
# K18 step 4: what limits the multi-row FP8 split (4 rows per block, 2,858 us for 8 rows of one
# global slot at 200K, about 0.3 TB/s of DRAM). k18_step4.patch adds timing-only variants on FP8
# slots, selected by ASTRAL_K18: noload (every key of a group read from the chunk's first row:
# cache hits), nocomp (loads only, no per-row work), r2 (2 rows per block), gk4 (4 keys per warp per
# round). Wrong output for noload / nocomp; only the per-launch kernel time counts. Builds the patch
# in $LAB/src/astral-k18, then k18_specprof.sh dsp at fixed k = 7 (8 rows per verify pass) with
# ASTRAL_KV8=1 after L tokens (default 65536) for base and each variant.
# usage: k18_step4.sh [L] [variants, default "base noload nocomp r2 gk4"]
set -u
source "$HOME/inkling-lab-v3/env.sh"
L=${1:-65536}; VS=${2:-base noload nocomp r2 gk4}
S="$LAB/src/astral-k18"; AST="$S/target/release/astral"
O="$LAB/runs/k18/$(date -u +%Y%m%dT%H%M%SZ)-step4"; mkdir -p "$O"; echo "$O" > "$LAB/runs/k18/LATEST_STEP4"
guard || exit 3
if [ "${NOBUILD:-}" != 1 ]; then
  rm -rf "$S/crates"; mkdir -p "$S"
  tar -C "$LAB/src/astral" --exclude='./target*' --exclude=./.git -cf - . | tar -C "$S" -xf -
  ( cd "$S" && patch -p1 < "$LAB/pkg/tools/k18/k18_step4.patch" ) || exit 1
  ( cd "$S" && export CARGO_TARGET_DIR="$S/target" ASTRAL_CUDA_ARCHS=89 NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc" CUDA_PATH="$LAB/toolchains/cuda-12.8" PATH="$LAB/toolchains/cuda-12.8/bin:$PATH" && nice -n 10 cargo build --release 2>&1 | grep -E "^error|Finished" | head -20 )
  guard || exit 3
fi
[ -x "$AST" ] || exit 1
sha256sum "$AST" | tee "$O/identity.txt"
F=$(find "$S/target/release/build" -name "inkling.fatbin" | head -1)
"$LAB/toolchains/cuda-12.8/bin/cuobjdump" -res-usage "$F" 2>&1 | grep -A1 "Function astral_ink_attn_split[mx]" | grep -v "^--" | paste - - | grep -oE "astral_ink_attn_split[a-z0-9_]*|REG:[0-9]+|STACK:[0-9]+" | paste - - - | tee "$O/res.txt"
for v in $VS; do
  echo "== $v L $L"
  e=(X=1); [ $v != base ] && e=(ASTRAL_K18=$v)
  env "${e[@]}" ASTRAL_KV8=1 SPEC_K=7 ASTRAL_SPEC_FIXED=1 bash "$LAB/pkg/tools/k18/k18_specprof.sh" dsp $L 64 "$AST" > "$O/prof_$v.out" 2>&1
  grep -E "gridZ [12]:|attn_split(m4|x)" "$O/prof_$v.out" | tee -a "$O/summary.txt"
done
guard || exit 3
echo STEP4_DONE

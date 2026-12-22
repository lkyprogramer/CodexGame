#!/usr/bin/env bash
# P0 host checks: precheck (fmt, clippy with kernels) then the host unit tests of the touched crates; nothing on the GPU.
# usage (from $LAB): bash scratch/p0/p0_chk.sh <bundle> <commit> <out>
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
cd "$LAB" || exit 1
O=$3; mkdir -p "$O"
bash scratch/q4_precheck.sh "$1" "$2" "$O" > "$O/pre.out" 2>&1; echo "precheck_rc=$?"
grep -E '^(commit|fmt|clippy|diag)' "$O/precheck.txt"
[ "$(sed -n 's/^fmt=//p' "$O/precheck.txt")" = 0 ] || head -80 "$O/fmt.log"
grep -E -A 14 '^error' "$O/clippy.log" | head -150
grep -q '^clippy=0' "$O/precheck.txt" || exit 1
export CARGO_TARGET_DIR="$LAB/build/q4m0-target" ASTRAL_CUDA_ARCHS=89 NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc" CUDA_PATH="$LAB/toolchains/cuda-12.8" PATH="$LAB/toolchains/cuda-12.8/bin:$PATH"
cd src/q4m0 || exit 1
nice -n 19 cargo test --release -j 2 -p astral-api -p astral-gpu -p astral-kernels -p astral-model > "$O/test.log" 2>&1; echo "test_rc=$?"
grep -E '^(test result|test .*FAILED|error)|panicked|^  (left|right)' "$O/test.log" | head -60
grep -E -A 14 '^error' "$O/test.log" | head -120

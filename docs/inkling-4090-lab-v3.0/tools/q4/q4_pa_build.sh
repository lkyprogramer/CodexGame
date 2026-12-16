#!/usr/bin/env bash
# pi acceptance (v3.0.453): build fork commit C (ASTRAL_REQUEST_LOG_ROUNDS) with l0_build.sh (precheck fmt + clippy, then the
# release binary runs/q4/bin/astral-q4-<C 8>), then run the astral-api unit tests of qwen4engine (CPU only).
# usage (from $LAB): (setsid bash scratch/q4_pa_build.sh <commit, full> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
cd "$LAB" || exit 1
C=${1:?commit}; O="$LAB/runs/q4/l0_build/${C:0:8}"
bash scratch/l0_build.sh "$C"
cat "$O/build.txt"
grep -q "^build=0" "$O/build.txt" || { echo "PA_BUILD_FAILED" >> "$O/build.txt"; exit 1; }
export CARGO_TARGET_DIR="$LAB/build/q4m0-target" ASTRAL_CUDA_ARCHS=89 NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc" CUDA_PATH="$LAB/toolchains/cuda-12.8" PATH="$LAB/toolchains/cuda-12.8/bin:$PATH"
cd src/q4m0 || exit 1
nice -n 19 cargo test --release -j 2 -p astral-api --lib qwen4engine > "$O/test.log" 2>&1
echo "test=$? $(grep -E '^test result' "$O/test.log" | tail -1)" >> "$O/build.txt"
echo "PA_BUILD_DONE" >> "$O/build.txt"

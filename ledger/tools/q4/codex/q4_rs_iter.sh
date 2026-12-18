#!/usr/bin/env bash
# Responses (v3.0.456) dev iteration, CPU only: fetch scratch/l0.bundle, check out commit C in src/q4m0, cargo fmt (the
# changes it makes go to <out>/fmt.patch), then the astral-api unit tests (release profile, shared target dir).
# usage (from $LAB): (setsid bash scratch/q4_rs_iter.sh <commit, full> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
cd "$LAB" || exit 1
C=${1:?commit}; O="$LAB/runs/q4/rs_iter/${C:0:8}"; mkdir -p "$O"; : > "$O/iter.txt"
git -C src/astral fetch -q "$LAB/scratch/l0.bundle" +q4-m0:refs/heads/q4-m0 || { echo "fetch failed" >> "$O/iter.txt"; exit 1; }
git -C src/q4m0 reset -q --hard && git -C src/q4m0 clean -fdq crates && git -C src/q4m0 checkout -q --detach "$C" || { echo "checkout failed" >> "$O/iter.txt"; exit 1; }
export CARGO_TARGET_DIR="$LAB/build/q4m0-target" ASTRAL_CUDA_ARCHS=89 NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc" CUDA_PATH="$LAB/toolchains/cuda-12.8" PATH="$LAB/toolchains/cuda-12.8/bin:$PATH"
cd src/q4m0 || exit 1
nice -n 19 cargo fmt --all > "$O/fmt.log" 2>&1; echo "fmt=$?" >> "$O/iter.txt"
git diff > "$O/fmt.patch"; echo "fmt_patch_lines=$(wc -l < "$O/fmt.patch")" >> "$O/iter.txt"
nice -n 19 cargo test --release -j 2 -p astral-api --lib > "$O/test.log" 2>&1
echo "test=$? $(grep -E '^test result' "$O/test.log" | tail -1)" >> "$O/iter.txt"
echo "ITER_DONE" >> "$O/iter.txt"

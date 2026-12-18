#!/usr/bin/env bash
# Q4-24 (v3.0.460) dev iteration, CPU only: fetch scratch/l0.bundle, check out fork commit C in src/q4m0, cargo fmt (the changes it
# makes go to <out>/fmt.patch), clippy on the crates the host tier touches, then the hostpark unit tests (astral-model) and the
# astral-api unit tests.
# v3.0.466: the bundle's branches are fetched into refs/remotes/bundle/* (the fork's line is main since q4-m0 was merged).
# usage (from $LAB): (setsid bash scratch/q4_hp_iter.sh <commit, full> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
cd "$LAB" || exit 1
C=${1:?commit}; O="$LAB/runs/q4/hp_iter/${C:0:8}"; mkdir -p "$O"; : > "$O/iter.txt"
git -C src/astral fetch -q "$LAB/scratch/l0.bundle" "+refs/heads/*:refs/remotes/bundle/*" || { echo "fetch failed" >> "$O/iter.txt"; exit 1; }
git -C src/q4m0 reset -q --hard && git -C src/q4m0 clean -fdq crates && git -C src/q4m0 checkout -q --detach "$C" || { echo "checkout failed" >> "$O/iter.txt"; exit 1; }
export CARGO_TARGET_DIR="$LAB/build/q4m0-target" ASTRAL_CUDA_ARCHS=89 NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc" CUDA_PATH="$LAB/toolchains/cuda-12.8" PATH="$LAB/toolchains/cuda-12.8/bin:$PATH"
cd src/q4m0 || exit 1
nice -n 19 cargo fmt --all > "$O/fmt.log" 2>&1; echo "fmt=$?" >> "$O/iter.txt"
git diff > "$O/fmt.patch"; echo "fmt_patch_lines=$(wc -l < "$O/fmt.patch")" >> "$O/iter.txt"
nice -n 19 cargo clippy --release -j 2 -p astral-gpu -p astral-model -p astral-api --all-targets > "$O/clippy.log" 2>&1; echo "clippy=$?" >> "$O/iter.txt"
for f in crates/gpu/src/lib.rs crates/model/src/qwen4/hostpark.rs crates/model/src/qwen4/session.rs crates/api/src/qwen4engine.rs crates/api/src/engine.rs; do echo "diag $f=$(grep -c -- "--> $f" "$O/clippy.log")" >> "$O/iter.txt"; done
nice -n 19 cargo test --release -j 2 -p astral-model --lib hostpark > "$O/test_model.log" 2>&1; echo "test_model=$? $(grep -E '^test result' "$O/test_model.log" | tail -1)" >> "$O/iter.txt"
nice -n 19 cargo test --release -j 2 -p astral-api --lib > "$O/test_api.log" 2>&1; echo "test_api=$? $(grep -E '^test result' "$O/test_api.log" | tail -1)" >> "$O/iter.txt"
echo "ITER_DONE" >> "$O/iter.txt"

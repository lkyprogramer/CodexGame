#!/usr/bin/env bash
# Pre-queue check of fork code (non-timed phases only; memory feedback-precheck-before-queue, v3.0.234): fetch <bundle>
# into src/astral, check out <commit> detached in src/q4m0, then
#   fmt     cargo fmt --all -- --check
#   clippy  cargo clippy --release -p astral-kernels -p astral-model -p astral-cli -p astral-testing -p astral-api
#           --all-targets (runs build.rs, so nvcc compiles every .cu); diagnostics counted per crate directory
# Writes <out>/precheck.txt ("<step>=<rc>" and "diag <dir>=<n>" lines) and <out>/clippy.log, <out>/fmt.log.
# v3.0.466: the fork has one line, main (q4-m0 merged and deleted 2026-12-18); the bundle's branches are fetched into
# refs/remotes/bundle/*, so the bundle may carry any branch name (src/astral's own main, the Inkling lab line, is left alone).
# usage (from $LAB): bash scratch/q4_precheck.sh <bundle> <commit, full> <out dir, absolute>
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
cd "$LAB" || exit 1
B=${1:?bundle}; C=${2:?commit}; O=${3:?out dir}
case $O in /*) ;; *) echo "out dir must be absolute" >&2; exit 1 ;; esac
bash scratch/safe_io.sh || { echo "timing phase: not checking"; exit 2; }
mkdir -p "$O" || exit 1
git -C src/astral fetch -q "$B" "+refs/heads/*:refs/remotes/bundle/*" || { echo "fetch failed"; exit 1; }
git -C src/q4m0 reset -q --hard && git -C src/q4m0 clean -fdq crates && git -C src/q4m0 checkout -q --detach "$C" || { echo "checkout failed"; exit 1; }
export CARGO_TARGET_DIR="$LAB/build/q4m0-target" ASTRAL_CUDA_ARCHS=89 NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc" CUDA_PATH="$LAB/toolchains/cuda-12.8" PATH="$LAB/toolchains/cuda-12.8/bin:$PATH"
cd src/q4m0 || exit 1
T="$O/precheck.txt"; : > "$T"
echo "commit=$(git rev-parse HEAD)" >> "$T"
nice -n 19 cargo fmt --all -- --check > "$O/fmt.log" 2>&1; echo "fmt=$?" >> "$T"
nice -n 19 cargo clippy --release -j 2 -p astral-kernels -p astral-model -p astral-cli -p astral-testing -p astral-api --all-targets > "$O/clippy.log" 2>&1
echo "clippy=$?" >> "$T"
for d in kernels-src kernels model cli testing api; do echo "diag crates/$d/=$(grep -c -- "--> crates/$d/" "$O/clippy.log")" >> "$T"; done
cat "$T"
grep -E "^(error|warning)" -A 6 "$O/clippy.log" | head -80

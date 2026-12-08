#!/usr/bin/env bash
# H2a early compile check (non-timed; separate worktree src/q4h1 and target build/q4h1-target): nvcc gemv.cu (sm_89),
# cargo clippy of kernels / model / testing / cli, cargo test astral-quant --lib. Output: runs/q4/h2a_early/.
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
cd "$LAB" || exit 1
O="$LAB/runs/q4/h2a_early"; rm -rf "$O"; mkdir -p "$O"
bash scratch/safe_io.sh || { echo "timing phase" > "$O/STATUS"; exit 1; }
git -C src/astral fetch -q "${2:-$LAB/scratch/q4r_h2a.bundle}" +q4-m0:refs/heads/q4-m0-h2a || { echo fetch-failed > "$O/STATUS"; exit 1; }
git -C src/q4h1 reset -q --hard && git -C src/q4h1 checkout -q --detach "$1" || { echo checkout-failed > "$O/STATUS"; exit 1; }
export CARGO_TARGET_DIR="$LAB/build/q4h1-target" ASTRAL_CUDA_ARCHS=89 NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc" CUDA_PATH="$LAB/toolchains/cuda-12.8" PATH="$LAB/toolchains/cuda-12.8/bin:$PATH"
cd src/q4h1
nice -n 19 "$NVCC" -fatbin -O3 -std=c++17 --expt-relaxed-constexpr -I crates/kernels-src/cu -gencode arch=compute_89,code=sm_89 -o "$O/gemv.fatbin" crates/kernels-src/cu/gemv.cu > "$O/nvcc.log" 2>&1; echo "nvcc=$?" >> "$O/STATUS"
nice -n 19 cargo fmt --all -- --check > "$O/fmt.log" 2>&1; echo "fmt=$?" >> "$O/STATUS"
nice -n 19 cargo clippy --release -j 2 -p astral-kernels -p astral-model -p astral-cli -p astral-testing --all-targets > "$O/clippy.log" 2>&1; echo "clippy=$?" >> "$O/STATUS"
nice -n 19 cargo test --release -j 2 -p astral-quant --lib > "$O/test_quant.log" 2>&1; echo "quant=$? $(grep -E '^test result' "$O/test_quant.log" | tail -1)" >> "$O/STATUS"
echo DONE >> "$O/STATUS"

#!/usr/bin/env bash
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
export CARGO_TARGET_DIR="$LAB/build/q4m0-target" ASTRAL_CUDA_ARCHS=89 NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc" CUDA_PATH="$LAB/toolchains/cuda-12.8" PATH="$LAB/toolchains/cuda-12.8/bin:$PATH"
R="$LAB/runs/q4/kv1"; cd "$LAB/src/q4m0" || exit 1
C=$(git rev-parse --short=8 HEAD)
nice -n 19 cargo test --release -j 4 -p astral-api -p astral-gpu -p astral-kvcache --lib > "$R/unit.log" 2>&1; echo "unit rc=$?"; grep -E "^test result|FAILED|panicked" "$R/unit.log"
nice -n 19 cargo build --release -j 4 -p astral-cli > "$R/build.log" 2>&1; rc=$?
[ $rc = 0 ] && cp -p "$CARGO_TARGET_DIR/release/astral" "$LAB/runs/q4/bin/astral-q4-$C" && sha256sum "$LAB/runs/q4/bin/astral-q4-$C" | tee "$R/binary.sha256"
echo "build rc=$rc $C"

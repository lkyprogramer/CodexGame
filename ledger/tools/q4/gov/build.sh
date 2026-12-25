#!/usr/bin/env bash
# build.sh <commit> [test|notest]: a clean checkout of the fork's commit, checks and the release binary.
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
export CARGO_TARGET_DIR="$LAB/build/gov-target" ASTRAL_CUDA_ARCHS=89 NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc" CUDA_PATH="$LAB/toolchains/cuda-12.8" PATH="$LAB/toolchains/cuda-12.8/bin:$PATH"
unset CARGO_BUILD_JOBS
G="$LAB/scratch/gov"; cd "$G/src" || exit 1
git fetch -q "$G/gov.bundle" '+refs/heads/*:refs/remotes/b/*' && git checkout -q --detach "$1" || exit 1
C=$(git rev-parse --short=8 HEAD); R="$LAB/runs/q4/gov/build-$C"; mkdir -p "$R"
if [ "${2:-test}" = test ]; then
  cargo fmt --all --check > "$R/fmt.log" 2>&1; echo "fmt rc=$?"
  nice cargo clippy --release -j 20 -p astral-kernels -p astral-model -p astral-api -p astral-cli -p astral-testing --all-targets > "$R/clippy.log" 2>&1; echo "clippy rc=$? warnings $(grep -c '^warning' "$R/clippy.log")"
  nice cargo test --release -j 20 -p astral-api -p astral-gpu -p astral-kvcache -p astral-quant -p astral-model --lib > "$R/unit.log" 2>&1; echo "unit rc=$?"; grep -E "^test result|FAILED|panicked|^error" "$R/unit.log" | head -20
fi
nice cargo build --release -j 20 -p astral-cli > "$R/build.log" 2>&1; rc=$?
[ $rc = 0 ] && cp -p "$CARGO_TARGET_DIR/release/astral" "$LAB/runs/q4/bin/astral-q4-$C" && sha256sum "$LAB/runs/q4/bin/astral-q4-$C" | sed "s#$HOME#~#" | tee "$R/binary.sha256"
echo "build rc=$rc $C"

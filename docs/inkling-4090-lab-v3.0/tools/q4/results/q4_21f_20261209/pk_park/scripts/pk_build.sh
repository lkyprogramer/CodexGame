#!/usr/bin/env bash
# Q4-22 park build (2026-12-13): fetch <bundle>, check out <commit>, fmt check, api lib tests, release astral-cli -> runs/q4/bin/astral-q4-<sha8>
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
cd "$LAB" || exit 1
BU=${1:?bundle}; C=${2:?commit}; O="$LAB/runs/pk_build"; mkdir -p "$O"; : > "$O/build.txt"
git -C src/astral fetch -q "$BU" +q4-m0:refs/heads/q4-m0 || { echo "fetch=1" >> "$O/build.txt"; exit 1; }
git -C src/q4m0 reset -q --hard && git -C src/q4m0 clean -fdq crates && git -C src/q4m0 checkout -q --detach "$C" || { echo "checkout=1" >> "$O/build.txt"; exit 1; }
export CARGO_TARGET_DIR="$LAB/build/q4m0-target" ASTRAL_CUDA_ARCHS=89 NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc" CUDA_PATH="$LAB/toolchains/cuda-12.8" PATH="$LAB/toolchains/cuda-12.8/bin:$PATH"
cd src/q4m0 || exit 1
echo "commit=$(git rev-parse HEAD)" >> "$O/build.txt"
nice -n 19 cargo fmt --all -- --check > "$O/fmt.log" 2>&1; echo "fmt=$?" >> "$O/build.txt"
nice -n 19 cargo test --release -j 2 -p astral-api --lib > "$O/test.log" 2>&1; echo "test=$?" >> "$O/build.txt"
nice -n 19 cargo build --release -j 2 -p astral-cli > "$O/build.log" 2>&1; echo "build=$?" >> "$O/build.txt"
F="$LAB/runs/q4/bin/astral-q4-$(git rev-parse HEAD | cut -c1-8)"
cp -p "$CARGO_TARGET_DIR/release/astral" "$F" && echo "bin=$F $(sha256sum "$F" | cut -c1-64)" >> "$O/build.txt"
echo done >> "$O/build.txt"

#!/usr/bin/env bash
# L0 build (v3.0.420): precheck (fmt, clippy) then cargo build --release -p astral-cli of fork commit C into runs/q4/bin/astral-q4-<C 8>.
# usage (from $LAB): (setsid bash scratch/l0_build.sh <commit, full> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
cd "$LAB" || exit 1
C=${1:?commit}; O="$LAB/runs/q4/l0_build/${C:0:8}"; mkdir -p "$O"
bash scratch/q4_precheck.sh "$LAB/scratch/l0.bundle" "$C" "$O/pre" > "$O/pre.out" 2>&1
grep -q "^fmt=0" "$O/pre/precheck.txt" && grep -q "^clippy=0" "$O/pre/precheck.txt" || { echo "precheck failed" > "$O/build.txt"; exit 1; }
export CARGO_TARGET_DIR="$LAB/build/q4m0-target" ASTRAL_CUDA_ARCHS=89 NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc" CUDA_PATH="$LAB/toolchains/cuda-12.8" PATH="$LAB/toolchains/cuda-12.8/bin:$PATH"
cd src/q4m0 || exit 1
[ "$(git rev-parse HEAD)" = "$C" ] || { echo "checkout mismatch" > "$O/build.txt"; exit 1; }
nice -n 19 cargo build --release -j 2 -p astral-cli > "$O/build.log" 2>&1
rc=$?; echo "build=$rc" > "$O/build.txt"
[ $rc = 0 ] && cp -p "$CARGO_TARGET_DIR/release/astral" "$LAB/runs/q4/bin/astral-q4-${C:0:8}" && echo "copied $(sha256sum "$LAB/runs/q4/bin/astral-q4-${C:0:8}" | cut -c1-16)" >> "$O/build.txt"

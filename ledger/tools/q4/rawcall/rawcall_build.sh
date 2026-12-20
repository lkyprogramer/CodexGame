#!/usr/bin/env bash
set -u
echo $$ > $HOME/inkling-lab-v3/scratch/rawcall/build.pid
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
C=11f28ca72cd5b6d9f4b44cb0376f777331f2233c; O=$HOME/inkling-lab-v3/scratch/rawcall
export CARGO_TARGET_DIR="$LAB/build/q4m0-target" ASTRAL_CUDA_ARCHS=89 NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc" CUDA_PATH="$LAB/toolchains/cuda-12.8" PATH="$LAB/toolchains/cuda-12.8/bin:$PATH"
cd $LAB/src/q4m0 || exit 1
[ "$(git rev-parse HEAD)" = "$C" ] || { echo "checkout mismatch" > $O/build.txt; exit 1; }
nice -n 19 cargo build --release -j 2 -p astral-cli > $O/build.log 2>&1
rc=$?; echo "build=$rc" > $O/build.txt
[ $rc = 0 ] && cp -p "$CARGO_TARGET_DIR/release/astral" "$LAB/runs/q4/bin/astral-q4-${C:0:8}" && echo "copied $(sha256sum "$LAB/runs/q4/bin/astral-q4-${C:0:8}" | cut -d' ' -f1)" >> $O/build.txt
echo done >> $O/build.txt

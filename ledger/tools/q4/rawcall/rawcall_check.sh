#!/usr/bin/env bash
set -u
echo $ > $HOME/inkling-lab-v3/scratch/rawcall/pid
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
O=$HOME/inkling-lab-v3/scratch/rawcall; mkdir -p $O
bash $HOME/inkling-lab-v3/scratch/q4_precheck.sh $O/rawcall.bundle 11f28ca72cd5b6d9f4b44cb0376f777331f2233c $O > $O/precheck.out 2>&1; rc=$?; echo "precheck_rc=$rc" >> $O/run.txt; [ $rc = 0 ] && grep -q "^fmt=0" $O/precheck.txt && grep -q "^clippy=0" $O/precheck.txt || { echo done >> $O/run.txt; exit 1; }
export CARGO_TARGET_DIR="$LAB/build/q4m0-target" ASTRAL_CUDA_ARCHS=89 NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc" CUDA_PATH="$LAB/toolchains/cuda-12.8" PATH="$LAB/toolchains/cuda-12.8/bin:$PATH"
cd $LAB/src/q4m0 && nice -n 19 cargo test --release -j 2 -p astral-api --lib > $O/test_api.log 2>&1; echo "test_api=$? $(grep -E '^test result' $O/test_api.log | tail -1)" >> $O/run.txt
echo done >> $O/run.txt

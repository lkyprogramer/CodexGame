#!/usr/bin/env bash
# K18 step 0: is the KV8 split attention limited by loads in flight or by the e4m3 decode? ncu's
# counters need admin rights here (RmProfilingAdminOnly), so kernel variants instead. Builds the
# fork with k18_step0.patch in a separate tree ($LAB/src/astral-k18, own target; timing only, never
# merged) and profiles plain decode after 130944 / 204800 tokens with t44_prof.sh:
#   gk8   GK = 8 keys per warp per round instead of 4 (twice the loads in flight; f16 and KV8);
#   nodq  KV8 without the e4m3 decode (same loads, wrong numbers).
# If gk8 brings KV8 near the bandwidth, loads in flight are the limit; if nodq does, the decode is.
set -u
source "$HOME/inkling-lab-v3/env.sh"
S="$LAB/src/astral-k18"
guard || exit 3
rm -rf "$S/crates"; mkdir -p "$S"
tar -C "$LAB/src/astral" --exclude='./target*' --exclude=./.git -cf - . | tar -C "$S" -xf -
( cd "$S" && patch -p1 < "$LAB/pkg/tools/k18/k18_step0.patch" ) || exit 1
cd "$S" || exit 1
export CARGO_TARGET_DIR="$S/target" ASTRAL_CUDA_ARCHS=89 NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc" CUDA_PATH="$LAB/toolchains/cuda-12.8" PATH="$LAB/toolchains/cuda-12.8/bin:$PATH"
nice cargo build --release 2>&1 | grep -E "^(error|warning: unused)|Finished" | head -20
[ -x "$S/target/release/astral" ] || exit 1
guard || exit 3
bash "$LAB/pkg/tools/t44/t44_prof.sh" "$S/target/release/astral" "${1:-130944:f16 130944:f16:ASTRAL_K18=gk8 130944:kv8 130944:kv8:ASTRAL_K18=gk8 130944:kv8:ASTRAL_K18=nodq 204800:kv8 204800:kv8:ASTRAL_K18=gk8 204800:kv8:ASTRAL_K18=nodq}" | grep -E "^==|astral_ink_attn_split|decode steps"

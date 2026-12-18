#!/usr/bin/env bash
# Q4-15 build of fork commit C in src/q4m0 (nice, non-timing phases only; same checkout as scratch/q4build.sh) into
# runs/q4/bin/astral-q4-<C 8>. Writes <out>/build.txt, one "<step>=<rc>" line per step, and <out>/build.log:
#   build       cargo build --release -p astral-cli
#   clippy      cargo clippy --release -p astral-api -p astral-model -p astral-cli --all-targets; the rc line holds the
#               number of diagnostics located in crates/api/ (other crates' counts go to the log)
#   fmt         cargo fmt --check on astral-api, astral-model, astral-cli
#   test_api    cargo test --release -p astral-api
#   test_model  cargo test --release -p astral-model --lib qwen4::
# usage (from $LAB): bash scratch/q4_15_build.sh <fork commit, full> <out dir>
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
cd "$LAB" || exit 1
C=${1:?commit}; O=${2:?out dir}
# Called by a queue as its first step (Q4_BUILD_IN_QUEUE=1, the queue has checked that no other queue runs), or by hand
# outside any timed phase.
[ "${Q4_BUILD_IN_QUEUE:-}" = 1 ] || bash scratch/safe_io.sh || { echo "timing phase: not building"; exit 2; }
git -C src/astral fetch -q "$LAB/scratch/q4r.bundle" +q4-m0:refs/heads/q4-m0 || exit 1
git -C src/q4m0 reset -q --hard && git -C src/q4m0 clean -fdq crates && git -C src/q4m0 checkout -q --detach "$C" || exit 1
export CARGO_TARGET_DIR="$LAB/build/q4m0-target" ASTRAL_CUDA_ARCHS=89 NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc" CUDA_PATH="$LAB/toolchains/cuda-12.8" PATH="$LAB/toolchains/cuda-12.8/bin:$PATH"
cd src/q4m0 || exit 1
L="$O/build.log"; T="$O/build.txt"; : > "$T"; : > "$L"
step() {  # name, command words; appends name=rc
  local k=$1; shift
  echo "== $k: $*" >> "$L"
  nice -n 19 "$@" >> "$L" 2>&1
  echo "$k=$?" >> "$T"
}
step build cargo build --release -j 2 -p astral-cli
if grep -q "^build=0" "$T"; then
  cp -p "$CARGO_TARGET_DIR/release/astral" "$LAB/runs/q4/bin/astral-q4-${C:0:8}" || echo "build=97" >> "$T"
fi
nice -n 19 cargo clippy --release -j 2 -p astral-api -p astral-model -p astral-cli --all-targets > "$O/clippy.log" 2>&1
echo "clippy_rc_raw=$?" >> "$L"
for d in crates/api/ crates/model/ crates/cli/; do echo "clippy diagnostics in $d: $(grep -c -- "--> $d" "$O/clippy.log")" >> "$L"; done
echo "clippy=$(grep -c -- "--> crates/api/" "$O/clippy.log")" >> "$T"
step fmt cargo fmt -p astral-api -p astral-model -p astral-cli -- --check
step test_api cargo test --release -j 2 -p astral-api
step test_model cargo test --release -j 2 -p astral-model --lib qwen4::

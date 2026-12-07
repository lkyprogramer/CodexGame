#!/usr/bin/env bash
# Q4-17b / Q4-17a2 D0 smoke (exploration only, no verdict; v3.0.236). Arms, all ASTRAL_P1_PREFILL=all:
#   b  as released (BF16 dense, f16 K / V)      q  ASTRAL_Q4_DENSE=q8      k  ASTRAL_Q4_DENSE=q8 ASTRAL_Q4_KV=fp8
# F (fork $2) has the Q8_0 shared-matrix GEMV (Q4-17a2) and qwen4-spec's plain-only mode (draft "none").
# Waits (up to 2 h) for q4_17a_smoke_e.sh (SMOKE_E_DONE), builds F from scratch/q4r_17c.bundle in src/q4m0 (nice,
# release, non-timed) and runs the qwen4 model unit tests there; then one GPU job at a time, guard before and after
# each, nvidia-smi memory every 100 ms, CUDA_MODULE_LOADING=EAGER, other ASTRAL_ switches unset:
#   K  selftest (adds the FP8 K / V and Q8_0 shared-matrix cases)
#   S  a1 a2 a3 l (queue 2026-12-07a's ids): qwen4-spec (DFlash2) --n 192; b, q, k
#   P  e3_12k: qwen4-spec (DFlash2) --n 32; b, q, k
#   L  plain only (draft none) --n 32: e3_54k (54,422 ids, capacity 56,320) b, q, k; then arm k at 131,072 ids
#      (capacity 133,120) and 204,800 ids (capacity 206,848), the e3_54k ids repeated (capacity and speed only: a
#      repeated text says nothing about quality)
# usage (from $LAB): (setsid bash scratch/q4_17bc_smoke.sh <package commit> <F commit, full> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/q417bc_smoke"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; FC=${2:?F commit}
F="$LAB/runs/q4/bin/astral-q4-${FC:0:8}"; Q7A="$LAB/runs/queue_20261207a"; QA="$LAB/runs/q4/q417a_smoke"; LP="$LAB/runs/q4/long_prompts"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
cd "$LAB" || exit 1
log "package $PC; F $FC; waiting for the Q4-17a E rerun"
for _ in $(seq 1 240); do grep -q "SMOKE_E_DONE" "$QA/STATUS" 2>/dev/null && break; sleep 30; done
grep -q "SMOKE_E_DONE" "$QA/STATUS" 2>/dev/null || { log "no SMOKE_E_DONE"; exit 1; }
bash scratch/safe_io.sh || { log "timing phase: not building"; exit 1; }
git -C src/astral fetch -q "$LAB/scratch/q4r_17c.bundle" +q4-m0:refs/heads/q4-m0 || { log "fetch failed"; exit 1; }
git -C src/q4m0 reset -q --hard && git -C src/q4m0 clean -fdq crates && git -C src/q4m0 checkout -q --detach "$FC" || { log "checkout failed"; exit 1; }
(
  export CARGO_TARGET_DIR="$LAB/build/q4m0-target" ASTRAL_CUDA_ARCHS=89 NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc" \
         CUDA_PATH="$LAB/toolchains/cuda-12.8" PATH="$LAB/toolchains/cuda-12.8/bin:$PATH"
  cd src/q4m0 && nice -n 19 cargo build --release -j 2 -p astral-cli > "$Q/build.log" 2>&1 \
    && cp -p "$CARGO_TARGET_DIR/release/astral" "$F"
) || { log "build failed (build.log)"; exit 1; }
log "built $(sha256sum "$F" | cut -c1-16)"
(
  export CARGO_TARGET_DIR="$LAB/build/q4m0-target" ASTRAL_CUDA_ARCHS=89 NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc" \
         CUDA_PATH="$LAB/toolchains/cuda-12.8" PATH="$LAB/toolchains/cuda-12.8/bin:$PATH"
  cd src/q4m0 && nice -n 19 cargo test --release -j 2 -p astral-model --lib qwen4:: > "$Q/test_model.log" 2>&1
); log "T qwen4 model tests rc=$?: $(grep -E '^test result' "$Q/test_model.log" | tail -1)"
for p in a1 a2 a3 l; do cp "$Q7A/$p.ids" "$Q/$p.ids" || { log "ids copy failed"; exit 1; }; done
cp "$LP/e3_12k.ids" "$Q/e3_12k.ids" && cp "$LP/e3_54k.ids" "$Q/e3_54k.ids" || { log "copy failed"; exit 1; }
tr -s ' \n' '\n' < "$LP/e3_54k.ids" | awk 'NF' > "$Q/e3_54k.col"
for n in 131072 204800; do
  for _ in 1 2 3 4; do cat "$Q/e3_54k.col"; done | head -n "$n" | tr '\n' ' ' > "$Q/rep_$n.ids"
  [ "$(wc -w < "$Q/rep_$n.ids")" -eq "$n" ] || { log "rep_$n.ids has the wrong length"; exit 1; }
done
rm -f "$Q/e3_54k.col"
export CUDA_MODULE_LOADING=EAGER
unset ASTRAL_SHARED_ROWS ASTRAL_STATE_COMMIT ASTRAL_GPU_GREEDY ASTRAL_MOE_GROUP ASTRAL_MOE_SORT ASTRAL_P1_PREFILL ASTRAL_HC_TILE ASTRAL_Q4_DENSE ASTRAL_Q4_KV ASTRAL_Q4_TMAX ASTRAL_Q4_PROFILE
g() { guard > "$Q/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
run() {  # tag, file stem, arm (b | q | k | -), astral words...
  local tag=$1 stem=$2 arm=$3 used S c; shift 3
  used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
  [ "$used" -lt 1024 ] || { log "$tag rc=98: GPU busy ($used MiB used)"; return; }
  nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -lms 100 > "$Q/$stem.mem" 2>/dev/null &
  S=$!
  case $arm in
    b) env ASTRAL_P1_PREFILL=all timeout 3600 "$F" "$@" > "$Q/$stem.log" 2>&1; c=$? ;;
    q) env ASTRAL_P1_PREFILL=all ASTRAL_Q4_DENSE=q8 timeout 3600 "$F" "$@" > "$Q/$stem.log" 2>&1; c=$? ;;
    k) env ASTRAL_P1_PREFILL=all ASTRAL_Q4_DENSE=q8 ASTRAL_Q4_KV=fp8 timeout 3600 "$F" "$@" > "$Q/$stem.log" 2>&1; c=$? ;;
    *) timeout 3600 "$F" "$@" > "$Q/$stem.log" 2>&1; c=$? ;;
  esac
  kill $S 2>/dev/null; wait $S 2>/dev/null
  log "$tag rc=$c peak $(sort -n "$Q/$stem.mem" | tail -1) MiB: $(tail -1 "$Q/$stem.log")"
  g "$stem"
}
g before
run "K selftest" K_selftest - selftest
for p in a1 a2 a3 l; do for a in b q k; do run "S $p $a" "S_${p}_$a" "$a" qwen4-spec "$M" "$D" "$Q/S_${p}_$a" --n 192 @"$Q/$p.ids"; done; done
for a in b q k; do run "P e3_12k $a" "P_e3_12k_$a" "$a" qwen4-spec "$M" "$D" "$Q/P_e3_12k_$a" --n 32 @"$Q/e3_12k.ids"; done
for a in b q k; do run "L e3_54k $a" "L_54k_$a" "$a" qwen4-spec "$M" none "$Q/L_54k_$a" --n 32 --capacity 56320 @"$Q/e3_54k.ids"; done
run "L 131072 k" L_131072_k k qwen4-spec "$M" none "$Q/L_131072_k" --n 32 --capacity 133120 @"$Q/rep_131072.ids"
run "L 204800 k" L_204800_k k qwen4-spec "$M" none "$Q/L_204800_k" --n 32 --capacity 206848 @"$Q/rep_204800.ids"
log "SMOKE_DONE"

#!/usr/bin/env bash
# LQ-V22a follow-up (cost report only; no verdict changes): queue_20261210v's "P t3" (qwen4-prof, --loop v2.2 --passes 3, capacity
# 32,768) ran out of device memory, so the contract's runs gate failed while every S2 - S5 gate passed. This re-runs the cost report
# for trunk / T1 / T3 on the first 16,384 ids of doc_32768 (capacity 16,384), and at 8,192 for any arm that fails at 16,384.
# Waits for q4_nsys3.sh and q4_s8ad_smoke.sh.
#
# usage (from $LAB): (setsid bash scratch/lq_v22a_cost.sh <package commit> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
PC=${1:?package commit}
while pgrep -f "scratch/(q4_nsys3|q4_s8ad_smoke)[.]sh" > /dev/null; do sleep 60; done
Q="$LAB/runs/queue_20261210v/cost"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
F="$LAB/runs/q4/bin/astral-q4-e8c6b45a"; M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; LQ="$LAB/dl_lq_v22"; QG="$LAB/runs/queue_20261207g"
cd "$LAB" || exit 1
log "package $PC; F $(sha256sum "$F" | cut -c1-16)"
for n in 16384 8192; do tr -s ' \n' '\n' < "$QG/doc_32768.ids" | grep -v '^$' | head -n $n | tr '\n' ' ' > "$Q/doc_$n.ids"; done
for x in "$F" "$Q/doc_16384.ids" "$LQ/ckpt_best.safetensors"; do [ -s "$x" ] || { log "missing $x"; exit 1; }; done
export CUDA_MODULE_LOADING=EAGER
for v in $(compgen -v ASTRAL_); do unset "$v"; done
g() { guard > "$Q/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
run() {  # tag, stem, capacity, extra words
  local tag=$1 stem=$2 cap=$3 used S c; shift 3
  g "$stem.0"
  used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
  [ "$used" -lt 1024 ] || { log "$tag rc=98: GPU busy ($used MiB used)"; return 98; }
  nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -lms 100 > "$Q/$stem.mem" 2>/dev/null &
  S=$!
  timeout 3600 "$F" qwen4-prof "$M" "$Q/$stem" --capacity "$cap" --decode 32 --reps 1 "$@" @"$Q/doc_$cap.ids" > "$Q/$stem.log" 2>&1; c=$?
  kill $S 2>/dev/null; wait $S 2>/dev/null
  log "$tag rc=$c peak $(sort -n "$Q/$stem.mem" | tail -1) MiB: $(tail -1 "$Q/$stem.log")"
  g "$stem.1"
  return $c
}
g before
for cap in 16384 8192; do
  run "P trunk $cap" "P_b_$cap" $cap
  run "P t1 $cap" "P_t1_$cap" $cap --loop "$LQ" --passes 1
  run "P t3 $cap" "P_t3_$cap" $cap --loop "$LQ" --passes 3 && break
done
g after
log "COST_DONE"

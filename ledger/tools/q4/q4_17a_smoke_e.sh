#!/usr/bin/env bash
# Q4-17a D0 smoke, part E rerun (v3.0.236; exploration, no verdict). q4_17a_smoke.sh called xm-score without the XM
# identity variables, so both E runs stopped at the identity check before scoring anything. Same binary, same 40 jobs
# (e1_40.jsonl), arms b (as released) and q (ASTRAL_Q4_DENSE=q8), both ASTRAL_P1_PREFILL=all; the identity exported
# as in q4_14d_queue.sh. One GPU job at a time, guard before and after each, nvidia-smi memory every 100 ms.
# usage (from $LAB): (setsid bash scratch/q4_17a_smoke_e.sh <F commit, full> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/q417a_smoke"; FC=${1:?F commit}; F="$LAB/runs/q4/bin/astral-q4-${FC:0:8}"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
cd "$LAB" || exit 1
{ [ -x "$F" ] && [ -s "$Q/e1_40.jsonl" ]; } || { log "E rerun: binary or jobs missing"; exit 1; }
export CUDA_MODULE_LOADING=EAGER
unset ASTRAL_SHARED_ROWS ASTRAL_STATE_COMMIT ASTRAL_GPU_GREEDY ASTRAL_MOE_GROUP ASTRAL_MOE_SORT ASTRAL_P1_PREFILL ASTRAL_HC_TILE ASTRAL_Q4_DENSE ASTRAL_Q4_KV ASTRAL_Q4_TMAX
export ASTRAL_Q4_PROFILE=P0 XM_ENGINE=astral XM_MODEL=qwen4-35b-a3b/radixark-nvfp4 XM_PROFILE=qwen4/astral/P0 XM_MODEL_ID=qwen4-35b-a3b/radixark-nvfp4 \
  XM_ENGINE_COMMIT="$FC" XM_BINARY_SHA256="$(sha256sum "$F" | cut -d" " -f1)" \
  XM_ASSET_SHA256=b3251d9a02dbf8b02fafffc9debc92ee461a46841d4d5330f7834834cdd9aedf \
  XM_TOKENIZER_SHA256=acfb8b5f1aefe5b6705cb33f4bd82e0525efcd6c26658f26a15397696983262e
g() { guard > "$Q/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
g E2_before
for a in b q; do
  used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
  [ "$used" -lt 1024 ] || { log "E2 $a rc=98: GPU busy ($used MiB used)"; continue; }
  rm -f "$Q/E_$a.jsonl"
  nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -lms 100 > "$Q/E2_$a.mem" 2>/dev/null &
  S=$!
  if [ "$a" = q ]; then
    env ASTRAL_P1_PREFILL=all ASTRAL_Q4_DENSE=q8 timeout 3600 "$F" xm-score "$M" "$Q/e1_40.jsonl" "$Q/E_$a.jsonl" > "$Q/E2_$a.log" 2>&1; c=$?
  else
    env ASTRAL_P1_PREFILL=all timeout 3600 "$F" xm-score "$M" "$Q/e1_40.jsonl" "$Q/E_$a.jsonl" > "$Q/E2_$a.log" 2>&1; c=$?
  fi
  kill $S 2>/dev/null; wait $S 2>/dev/null
  log "E2 $a rc=$c peak $(sort -n "$Q/E2_$a.mem" | tail -1) MiB: $(tail -1 "$Q/E2_$a.log")"
  g "E2_$a"
done
log "SMOKE_E_DONE"

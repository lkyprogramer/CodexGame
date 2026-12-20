#!/usr/bin/env bash
# v3.0.484 part 1: the same speed test for both engines, then llama.cpp b4db4eb against 3e09b63 (patched) and the settings of the new one.
# Waits for the task checks and the download, so that nothing else runs. Production is stopped for the Glimmer part and started at the end.
set -u; O=$HOME/inkling-lab-v3/runs/q4/gl_g4; mkdir -p "$O"; source "$HOME/inkling-lab-v3/scratch/gl/gl_lib.sh"; J=$O/speed.jsonl; B="python3 -IB scratch/gl/gl_bench.py"; SP="python3 -IB $HOME/glimmer/g3/bin/speed.py"
until grep -q VAL_DONE ~/glimmer/g3/val5.txt && grep -qE 'GET_DONE|PIP_FAIL|DL_FAIL' ~/glimmer/mi/get.txt; do sleep 5; done
OLD=$HOME/glimmer/llama.cpp/build/bin/llama-server; NEW=$HOME/glimmer/g4/llama-server; C="-c 204800 -b 4096"; D7="--spec-draft-n-max 7 --spec-draft-sampling probabilistic"; D5=$(echo "$D7" | sed "s/n-max 7/n-max 5/"); D10=$(echo "$D7" | sed "s/n-max 7/n-max 10/")
guard; log "qwen speed, production up"; $SP 18345 $J qwen4 decode prefill cliff --model openclaw/Qwen4-35B-A3B >> "$O/err.txt" 2>&1; log "qwen done rc $?"
trap 'kill $(cat "$O/server.pid" 2>/dev/null) 2>/dev/null; prod_start; guard; log PART1_DONE' EXIT
prod_stop; for _ in $(seq 60); do [ "$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)" -lt 1500 ] && break; sleep 1; done
go() { local n=$1 ub=$2 df=$3; shift 3; gl_up $n $C -ub $ub $df && { $SP $PORT $J $n "$@" >> "$O/err.txt" 2>&1; log "$n rc $?"; [ "$n" = new_ub2048 ] && { $B long $O/long.jsonl >> "$O/err.txt" 2>&1; log "200K prompt done, $(nvidia-smi --query-gpu=memory.used --format=csv,noheader | head -1)"; }; [ "$n" = new_n7 ] && { $B crash $O/crash.jsonl >> "$O/err.txt" 2>&1; log "long letters test, server alive: $(kill -0 $GP 2>/dev/null && echo yes || echo no)"; }; gl_down; }; }
GB=$OLD; go old_n7 512 "$DRAFT $D7" decode prefill --depths 0,32000
GB=$NEW; go new_n7 512 "$DRAFT $D7" decode prefill cliff
go new_n5 512 "$DRAFT $D5" decode --depths 0,32000
go new_n10 512 "$DRAFT $D10" decode --depths 0,32000
go new_ub2048 2048 "$DRAFT $D7" prefill
go new_plain 512 "" decode
# Meta's own engine with its INT4 checkpoint: a measured reference for a native port. First setting that comes up is measured, with and without its draft.
export HF_HOME=$HOME/glimmer/mi/hf HF_HUB_OFFLINE=1
meta() { # <name> <args ...>
  local n=$1 i; shift; (cd ~/glimmer/mi; exec venv/bin/muse-inference serve --host 127.0.0.1 --port $PORT --concurrency 1 "$@") > "$O/serve_$n.txt" 2>&1 < /dev/null & GP=$!; echo $GP > "$O/server.pid"
  for i in $(seq 360); do kill -0 $GP 2>/dev/null || { log "$n exited: $(tail -2 "$O/serve_$n.txt" | cut -c1-300)"; return 1; }; curl -sf -m 2 http://127.0.0.1:$PORT/v1/models > "$O/models_$n.json" 2>/dev/null && break; sleep 0.5; done
  [ -s "$O/models_$n.json" ] || { log "$n not up in 180 s"; gl_down; return 1; }; log "$n up, $(nvidia-smi --query-gpu=memory.used --format=csv,noheader | head -1): $*"; }
mid() { python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["data"][0]["id"])' "$1"; }
if grep -q GET_DONE ~/glimmer/mi/get.txt; then
  for a in "--context 131072" "--context 131072 --kv-storage q4_gs32_zpf16" "--context 65536"; do
    meta meta_df --dflash $a || continue; $SP $PORT $J meta_df decode prefill cliff --depths 0,32000,100000 --model "$(mid "$O/models_meta_df.json")" >> "$O/err.txt" 2>&1; log "meta_df rc $?"; gl_down
    meta meta_plain --no-dflash $a && { $SP $PORT $J meta_plain decode --depths 0,32000,100000 --model "$(mid "$O/models_meta_plain.json")" >> "$O/err.txt" 2>&1; log "meta_plain rc $?"; gl_down; }; break
  done
else log "meta engine not installed"; fi

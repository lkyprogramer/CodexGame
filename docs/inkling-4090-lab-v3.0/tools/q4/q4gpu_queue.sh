#!/usr/bin/env bash
# Queue 2026-12-04x: Q4-08 GPU P0 parity (WQ-A; contract 07_tasks Q4 M1 row, v3.0.182). qwen4-gpu (fork q4-m0 156ce977)
# on p1-p3 with the teacher-forced pass, the one-token-per-launch check and 32 greedy steps; compared with the
# refd oracle by scratch/q4gpu_cmp.py. Waits for queue w; needs an idle GPU.
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/queue_20261204x"; [ -e "$Q" ] && { echo "queue dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
W="$LAB/runs/queue_20261204w/STATUS"
log "waiting for queue w"
while ! grep -q QUEUE_DONE "$W" 2>/dev/null; do
  pgrep -f '^bash scratch/queue_20261204w[.]sh$' > /dev/null || { sleep 5; grep -q QUEUE_DONE "$W" 2>/dev/null && break; log "queue w ended without QUEUE_DONE"; exit 1; }
  sleep 60
done
log "queue w done"
B="$LAB/runs/q4/bin/astral-q4-156ce977"; R=$(cat "$LAB/runs/q4/LATEST_REFD" 2>/dev/null)
[ -x "$B" ] && [ -n "$R" ] && grep -q DONE "$R/STATUS" && ! grep -q DIFFER "$R/STATUS" || { log "binary or oracle missing ($B, $R)"; exit 1; }
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; TOK="$MODELS/qwen4/qwen-qwen4-35b-a3b@849378c/tokenizer-compat/tokenizer.json"
O="$LAB/runs/q4/gpu_$(date -u +%Y%m%dT%H%M%SZ)"; mkdir -p "$O" || exit 1; echo "$O" > "$LAB/runs/q4/LATEST_GPU"
log "run $O binary sha256 $(sha256sum "$B" | cut -c1-64) oracle $R"
guard > "$Q/guard0.txt" 2>&1 || { log "guard rc=3"; exit 3; }
used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
[ "$used" -lt 1024 ] || { log "GPU busy: $used MiB used"; exit 1; }
for p in p1 p2 p3; do
  nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -lms 1000 > "$O/$p.mem" 2>/dev/null &
  S=$!
  timeout 2400 "$B" qwen4-gpu "$M" "$O/$p" --teacher "$R/$p" --generate 32 @"$R/$p.ids" > "$O/$p.log" 2>&1; c=$?
  kill $S 2>/dev/null; wait $S 2>/dev/null
  log "$p rc=$c peak $(sort -n "$O/$p.mem" | tail -1) MiB: $(tail -1 "$O/$p.log")"
  guard > "$Q/guard_$p.txt" 2>&1 || { log "guard rc=3 after $p"; exit 3; }
  [ $c = 0 ] || { log "stopping: $p failed"; break; }
done
"$LAB/venv-q4/bin/python" -I "$LAB/scratch/q4gpu_cmp.py" "$R" "$O" "$TOK" > "$O/cmp.out" 2>&1; log "cmp rc=$? $(tail -1 "$O/cmp.out")"
guard > "$Q/guard_end.txt" 2>&1; log "guard rc=$?"
log QUEUE_DONE

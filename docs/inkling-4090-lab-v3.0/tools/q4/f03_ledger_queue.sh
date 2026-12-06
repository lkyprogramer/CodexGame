#!/usr/bin/env bash
# Queue 2026-12-06e (v3.0.203): LQ-F03 state ledger on real weights (contract: docs/07_tasks.md, LQ row, F03, v3.0.203).
# F = fork $2 (Session::state_ledger; qwen4-gpu / qwen4-txn report device memory at context, weights, session, end).
# One GPU job at a time:
#   R. Q4-08's three prompts as queue 2026-12-06c ran them: sha256 of runs/q4/gpu_20261205T071812Z kept;
#   C. Q4-08 p1 at capacity 16,384 and 57,344 (16 greedy steps);
#   T. qwen4-txn on s (Q4-08 p2), txn arm only: the speculative snapshot is allocated and counted.
# nvidia-smi samples memory.used every 100 ms during each run (a read-only query; the peaks are report only).
# The verdict is f03_ledger_check.py's alone (scratch/ copy); the f32 files go only after it says PASS and its receipt
# f03.json is on disk. On FAIL, a crash or a missing receipt everything stays.
# usage (from $LAB): setsid bash scratch/queue_20261206e.sh <package commit> <F commit, full>
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/queue_20261206e"; [ -e "$Q" ] && { echo "queue dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; FC=${2:?F commit}
F="$LAB/runs/q4/bin/astral-q4-${FC:0:8}"
R8="$LAB/runs/q4/gpu_20261205T071812Z"; RD="$LAB/runs/q4/refd_20261204T222613Z"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"
PY="$LAB/venv-convert/bin/python"; CK="$LAB/scratch/f03_ledger_check.py"
for x in "$F" "$PY"; do [ -x "$x" ] || { log "missing $x"; log "RESULT not run"; exit 1; }; done
for x in "$R8/p1.logits.f32" "$RD/p1.ids" "$RD/p2.ids" "$CK"; do [ -s "$x" ] || { log "missing $x"; log "RESULT not run"; exit 1; }; done
log "package $PC; F $FC $(sha256sum "$F" | cut -c1-16)"
gpu_idle() { local used; used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1); [ "$used" -lt 1024 ] || { log "GPU busy before $1: $used MiB used"; log "RESULT not run"; exit 1; }; }
g() { guard > "$Q/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
rcs=0
run() {
  local name=$1 label=$2 c S; shift 2
  gpu_idle "$label"
  nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -lms 100 > "$Q/peak_$name.txt" 2> /dev/null &
  S=$!
  timeout 2400 "$F" "$@" > "$Q/$name.log" 2>&1; c=$?
  kill "$S" 2> /dev/null; wait "$S" 2> /dev/null
  log "$label rc=$c: $(tail -1 "$Q/$name.log")"; [ $c = 0 ] || rcs=1
  g "$name"
}
cd "$LAB" || exit 1
cp "$RD/p2.ids" "$Q/s.ids" || { log "ids copy failed"; log "RESULT not run"; exit 1; }
g before
for p in p1 p2 p3; do
  run "r_$p" "R $p" qwen4-gpu "$M" "$Q/r_$p" --teacher "$RD/$p" --generate 32 @"$RD/$p.ids"
done
for c in 16384 57344; do
  run "c_$c" "C $c" qwen4-gpu "$M" "$Q/c_$c" --capacity "$c" --generate 16 @"$RD/p1.ids"
done
run t_s "T s" qwen4-txn "$M" "$Q/t_s" --capacity 8192 --arms txn @"$Q/s.ids"
"$PY" -I "$CK" "$Q" --r8 "$R8" --rcs "$rcs" --out "$Q/f03.json" > "$Q/f03.out" 2>&1; cc=$?
V=$(tail -1 "$Q/f03.out"); { [ "$cc" = 0 ] && [ "$V" = PASS ]; } || V=FAIL
sync
log "F03 ledger strict check rc=$cc: $V"
if [ "$V" = PASS ] && [ -s "$Q/f03.json" ]; then
  rm -f "$Q"/*.f32
  log "f32 deleted (R sha256 equal to the Q4-08 receipts)"
else
  log "all f32 kept (strict check $V)"
fi
g after
log "RESULT LQ-F03 state ledger verdict $V"
log "QUEUE_DONE"

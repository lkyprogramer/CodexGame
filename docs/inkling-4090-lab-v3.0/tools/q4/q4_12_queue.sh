#!/usr/bin/env bash
# Queue 2026-12-06c (v3.0.200): Q4-12, the device state transaction on real weights (contract: docs/07_tasks.md, Q4-12
# row, v3.0.200). F = fork $2 (Session::verify / commit / rollback, qwen4-txn). One GPU job at a time:
#   R. Q4-08's three prompts through qwen4-gpu as queue 2026-12-06a ran them (teacher, 32 greedy steps): logits, layers,
#      stepwise and teacher-layer files must keep the sha256 of runs/q4/gpu_20261205T071812Z (plain launches unchanged);
#   T. qwen4-txn on s (Q4-08 p2, 26 ids) and l (the Q4-09b prompt, 6,144 ids: the sparse QSA path): plain greedy
#      reference, then the arms txn, gdn, ple, replay over k = 1..7, j = 0..k, one rollback per k, 8 tail steps.
# The verdict is q4_12_check.py's alone (scratch/ copy); the f32 files are deleted only after it says PASS and its
# receipt q12.json is on disk (sha256 kept there). On FAIL, a crash or a missing receipt everything stays.
# usage (from $LAB): setsid bash scratch/queue_20261206c.sh <package commit> <F commit, full>
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/queue_20261206c"; [ -e "$Q" ] && { echo "queue dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; FC=${2:?F commit}
F="$LAB/runs/q4/bin/astral-q4-${FC:0:8}"
R8="$LAB/runs/q4/gpu_20261205T071812Z"; RD="$LAB/runs/q4/refd_20261204T222613Z"; Q9B="$LAB/runs/q4/q409b_20261205T061526Z"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"
PY="$LAB/venv-convert/bin/python"; CK="$LAB/scratch/q4_12_check.py"
for x in "$F" "$PY"; do [ -x "$x" ] || { log "missing $x"; log "RESULT not run"; exit 1; }; done
for x in "$R8/p1.logits.f32" "$RD/p2.ids" "$Q9B/ids.txt" "$CK"; do [ -s "$x" ] || { log "missing $x"; log "RESULT not run"; exit 1; }; done
log "package $PC; F $FC $(sha256sum "$F" | cut -c1-16)"
gpu_idle() { local used; used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1); [ "$used" -lt 1024 ] || { log "GPU busy before $1: $used MiB used"; log "RESULT not run"; exit 1; }; }
g() { guard > "$Q/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
cd "$LAB" || exit 1
cp "$RD/p2.ids" "$Q/s.ids" && cp "$Q9B/ids.txt" "$Q/l.ids" || { log "ids copy failed"; log "RESULT not run"; exit 1; }
g before
rcs=0
for p in p1 p2 p3; do
  gpu_idle "R $p"
  timeout 2400 "$F" qwen4-gpu "$M" "$Q/r_$p" --teacher "$RD/$p" --generate 32 @"$RD/$p.ids" > "$Q/r_$p.log" 2>&1; c=$?
  log "R $p rc=$c: $(tail -1 "$Q/r_$p.log")"; [ $c = 0 ] || rcs=1
  g "r_$p"
done
for p in s l; do
  gpu_idle "T $p"
  timeout 3600 "$F" qwen4-txn "$M" "$Q/$p" @"$Q/$p.ids" > "$Q/t_$p.log" 2>&1; c=$?
  log "T $p rc=$c: $(tail -1 "$Q/t_$p.log")"; [ $c = 0 ] || rcs=1
  g "t_$p"
done
# The verdict is the strict check's alone; the raw files go only after it says PASS and its receipt is on disk.
"$PY" -I "$CK" "$Q" --r8 "$R8" --rcs "$rcs" --out "$Q/q12.json" > "$Q/q12.out" 2>&1; cc=$?
V=$(tail -1 "$Q/q12.out"); { [ "$cc" = 0 ] && [ "$V" = PASS ]; } || V=FAIL
sync
log "Q4-12 strict check rc=$cc: $V"
if [ "$V" = PASS ] && [ -s "$Q/q12.json" ]; then
  rm -f "$Q"/r_p?.*.f32 "$Q"/s.*.f32 "$Q"/l.*.f32
  log "f32 deleted (sha256 in q12.json)"
else
  log "all f32 kept (strict check $V)"
fi
g after
log "RESULT Q4-12 device state transaction verdict $V"
log "QUEUE_DONE"

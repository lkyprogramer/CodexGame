#!/usr/bin/env bash
# Queue 2026-12-06h (v3.0.209): Q4-13, greedy speculative decoding with the RadixArk DFlash2 draft on the GPU (contract:
# docs/07_tasks.md, Q4-13 row, v3.0.209). F = fork $2 (GpuDraft, Session::attach_draft / propose, qwen4-spec). One GPU job
# at a time, guard before and after each, nvidia-smi sampling memory every 100 ms during S and W:
#   R. Q4-08's three prompts through qwen4-gpu as queues 2026-12-06a / c ran them (teacher, 32 greedy steps): the files
#      must keep the sha256 of runs/q4/gpu_20261205T071812Z (the tap copies leave plain launches bit for bit unchanged);
#   S. qwen4-spec on a1, a2, a3 (Q4-11's chat prompts) and l (the Q4-09b prompt, 6,144 ids): 192 plain greedy tokens
#      without the draft, then the speculative rounds with it from a reset session;
#   W. qwen4-spec --sweep: the GPU draft's proposal at every anchor of Q4-11's a1..a3 streams (the CPU's paths are in
#      runs/queue_20261206a/ab_*.json) and of l's prompt + S_l's plain tokens.
# The verdict is q4_13_check.py's alone (scratch/ copy). Only R writes f32; it is deleted only after the check says PASS
# and its receipt q13.json is on disk (sha256 kept there). On FAIL, a crash or a missing receipt everything stays.
# usage (from $LAB): setsid bash scratch/queue_20261206h.sh <package commit> <F commit, full>
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/queue_20261206h"; [ -e "$Q" ] && { echo "queue dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; FC=${2:?F commit}
F="$LAB/runs/q4/bin/astral-q4-${FC:0:8}"
R8="$LAB/runs/q4/gpu_20261205T071812Z"; RD="$LAB/runs/q4/refd_20261204T222613Z"; Q9B="$LAB/runs/q4/q409b_20261205T061526Z"
Q11="$LAB/runs/queue_20261206a"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
PY="$LAB/venv-convert/bin/python"; CK="$LAB/scratch/q4_13_check.py"
for x in "$F" "$PY"; do [ -x "$x" ] || { log "missing $x"; log "RESULT not run"; exit 1; }; done
for x in "$R8/p1.logits.f32" "$RD/p1.ids" "$Q9B/ids.txt" "$Q11/ab_a1.json" "$Q11/a1.full.ids" "$D/config.json" "$CK"; do
  [ -s "$x" ] || { log "missing $x"; log "RESULT not run"; exit 1; }
done
log "package $PC; F $FC $(sha256sum "$F" | cut -c1-16)"
gpu_idle() { local used; used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1); [ "$used" -lt 1024 ] || { log "GPU busy before $1: $used MiB used"; log "RESULT not run"; exit 1; }; }
g() { guard > "$Q/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
spec() {  # tag, file stem, qwen4-spec words after <dir> <draft> <out>...
  local tag=$1 stem=$2; shift 2
  gpu_idle "$tag"
  nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -lms 100 > "$Q/$stem.mem" 2>/dev/null &
  local sm=$!
  timeout 3600 "$F" qwen4-spec "$M" "$D" "$Q/$stem" "$@" > "$Q/$stem.log" 2>&1; c=$?
  kill "$sm" 2>/dev/null; wait "$sm" 2>/dev/null
  log "$tag rc=$c: peak $(sort -n "$Q/$stem.mem" | tail -1) MiB; $(tail -1 "$Q/$stem.log")"; [ $c = 0 ] || rcs=1
  g "$stem"
}
cd "$LAB" || exit 1
for p in a1 a2 a3; do cp "$Q11/$p.ids" "$Q/$p.ids" || { log "ids copy failed"; log "RESULT not run"; exit 1; }; done
cp "$Q9B/ids.txt" "$Q/l.ids" || { log "ids copy failed"; log "RESULT not run"; exit 1; }
g before
rcs=0
for p in p1 p2 p3; do
  gpu_idle "R $p"
  timeout 2400 "$F" qwen4-gpu "$M" "$Q/r_$p" --teacher "$RD/$p" --generate 32 @"$RD/$p.ids" > "$Q/r_$p.log" 2>&1; c=$?
  log "R $p rc=$c: $(tail -1 "$Q/r_$p.log")"; [ $c = 0 ] || rcs=1
  g "r_$p"
done
for p in a1 a2 a3 l; do spec "S $p" "S_$p" --n 192 @"$Q/$p.ids"; done
# l's sweep stream: its prompt and S_l's plain tokens (a1..a3 use Q4-11's streams, which S must reproduce).
"$PY" -I -c "import json, sys; j = json.load(open(sys.argv[1])); print(' '.join(map(str, j['ids'] + j['plain']['tokens'])))" "$Q/S_l.json" > "$Q/l.full.ids" || rcs=1
for p in a1 a2 a3; do spec "W $p" "W_$p" --sweep "$(wc -w < "$Q/$p.ids")" @"$Q11/$p.full.ids"; done
spec "W l" "W_l" --sweep 6144 @"$Q/l.full.ids"
# The verdict is the strict check's alone; the raw files go only after it says PASS and its receipt is on disk.
"$PY" -I "$CK" "$Q" --r8 "$R8" --q11 "$Q11" --rcs "$rcs" --out "$Q/q13.json" > "$Q/q13.out" 2>&1; cc=$?
V=$(tail -1 "$Q/q13.out"); { [ "$cc" = 0 ] && [ "$V" = PASS ]; } || V=FAIL
sync
log "Q4-13 strict check rc=$cc: $V"
if [ "$V" = PASS ] && [ -s "$Q/q13.json" ]; then
  rm -f "$Q"/r_p?.*.f32
  log "R f32 deleted (sha256 in q13.json)"
else
  log "all files kept (strict check $V)"
fi
g after
log "RESULT Q4-13 DFlash2 greedy speculative decoding verdict $V"
log "QUEUE_DONE"

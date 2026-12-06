#!/usr/bin/env bash
# Queue 2026-12-06f (v3.0.204): LQ-F04, the first three KernelContracts (tools/q4/kernel_contracts.json) on binary F = fork $2
# (contract: docs/07_tasks.md, LQ row, F04, v3.0.204). Waits for queue 2026-12-06e (one GPU job at a time), then:
#   M.    nisa01_manifest.py on F (CPU);
#   H p1. nsys CUDA trace (no counters) of qwen4-gpu on Q4-08 p1, 16 greedy steps;
#   H l.  nsys CUDA trace of qwen4-txn on the Q4-09b prompt (6,144 ids), txn arm only: prefill in launches of 128,
#         single-token steps, verify launches of 2..8 rows, commit replays (KC-01's bitwise evidence);
#   D.    qwen4-gpu dumps of layers 3 and 39 on the same prompt with the default score cap and with --score-bytes 1
#         (KC-03's bitwise evidence; not traced).
# Traces are exported to sqlite for exact shared-memory bytes. The verdict is kernel_contract_check.py's alone; dumps,
# traces and f32 go only after it says PASS and its receipt kc.json is on disk.
# usage (from $LAB): setsid bash scratch/queue_20261206f.sh <package commit> <F commit, full>
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/queue_20261206f"; [ -e "$Q" ] && { echo "queue dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; FC=${2:?F commit}
F="$LAB/runs/q4/bin/astral-q4-${FC:0:8}"; RD="$LAB/runs/q4/refd_20261204T222613Z"; Q9B="$LAB/runs/q4/q409b_20261205T061526Z"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; B="$LAB/build/q4m0-target/release/build"; S="$LAB/src/q4m0"
PY="$LAB/venv-convert/bin/python"; CU="$LAB/toolchains/cuda-12.8/bin/cuobjdump"
MK="$LAB/scratch/nisa01_manifest.py"; CK="$LAB/scratch/kernel_contract_check.py"; KC="$LAB/scratch/kernel_contracts.json"
for x in "$F" "$PY" "$CU"; do [ -x "$x" ] || { log "missing $x"; log "RESULT not run"; exit 1; }; done
for x in "$MK" "$CK" "$KC" "$RD/p1.ids" "$Q9B/ids.txt"; do [ -s "$x" ] || { log "missing $x"; log "RESULT not run"; exit 1; }; done
command -v nsys > /dev/null || { log "no nsys"; log "RESULT not run"; exit 1; }
[ -z "${ASTRAL_GDN_RECUR:-}${ASTRAL_GDN_TWOPASS:-}" ] || { log "ASTRAL_GDN_* set"; log "RESULT not run"; exit 1; }
log "package $PC; F $FC $(sha256sum "$F" | cut -c1-16); waiting for queue 2026-12-06e"
while pgrep -f "^bash scratch/queue_20261206e.sh" > /dev/null; do sleep 30; done
gpu_idle() { local used; used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1); [ "$used" -lt 1024 ] || { log "GPU busy before $1: $used MiB used"; log "RESULT not run"; exit 1; }; }
g() { guard > "$Q/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
cd "$LAB" || exit 1
cp "$Q9B/ids.txt" "$Q/l.ids" || { log "ids copy failed"; log "RESULT not run"; exit 1; }
rcs=0
nice -n 10 "$PY" -I "$MK" "$F" "$B" "$S" --cuobjdump "$CU" --out "$Q/manifest.json" > "$Q/manifest.out" 2>&1; c=$?
log "M rc=$c: $(tail -1 "$Q/manifest.out")"; [ $c = 0 ] || rcs=1
g before
traced() {
  local name=$1; shift
  gpu_idle "H $name"
  timeout 3600 nsys profile --trace=cuda --sample=none --cpuctxsw=none --force-overwrite true -o "$Q/$name" "$F" "$@" > "$Q/h_$name.log" 2>&1; local c=$?
  [ $c = 0 ] && { nsys export --type sqlite --force-overwrite true --output "$Q/$name.sqlite" "$Q/$name.nsys-rep" > "$Q/x_$name.log" 2>&1; c=$?; }
  log "H $name rc=$c: $(grep -v '^Generat\|^Processing\|^\[\|nsys-rep\|^ *$' "$Q/h_$name.log" | tail -1)"; [ $c = 0 ] || rcs=1
  g "h_$name"
}
traced p1 qwen4-gpu "$M" "$Q/g_p1" --generate 16 @"$RD/p1.ids"
traced l qwen4-txn "$M" "$Q/t_l" --arms txn @"$Q/l.ids"
for d in def one; do
  gpu_idle "D $d"
  sb=(); [ $d = one ] && sb=(--score-bytes 1)
  timeout 3600 "$F" qwen4-gpu "$M" "$Q/d_$d" --dump-layers 3,39 "${sb[@]}" @"$Q/l.ids" > "$Q/d_$d.log" 2>&1; c=$?
  log "D $d rc=$c: $(tail -1 "$Q/d_$d.log")"; [ $c = 0 ] || rcs=1
  g "d_$d"
done
"$PY" -I "$CK" "$KC" "$Q" "$F" --rcs "$rcs" --out "$Q/kc.json" > "$Q/kc.out" 2>&1; cc=$?
V=$(tail -1 "$Q/kc.out"); { [ "$cc" = 0 ] && [ "$V" = PASS ]; } || V=FAIL
sync
log "F04 KernelContract strict check rc=$cc: $V"
if [ "$V" = PASS ] && [ -s "$Q/kc.json" ]; then
  rm -f "$Q"/*.f32 "$Q"/*.u32 "$Q"/*.nsys-rep "$Q"/*.sqlite
  log "dumps, traces and f32 deleted (sha256 equality and trace summaries in kc.json)"
else
  log "all outputs kept ($V)"
fi
g after
log "RESULT LQ-F04 KernelContract KC-01..03 verdict $V"
log "QUEUE_DONE"

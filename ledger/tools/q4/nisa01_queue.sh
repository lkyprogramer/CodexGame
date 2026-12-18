#!/usr/bin/env bash
# Queue 2026-12-06d (v3.0.200): LQ-F03 / NISA-01 on the Q4-12 binary (contract: docs/07_tasks.md, LQ row, F03, v3.0.200).
# Waits for queue 2026-12-06c (one GPU job at a time), then:
#   M. nisa01_manifest.py: binary -> embedded fatbins -> sm_89 cubins -> symbols with resource usage (CPU);
#   H. nsys CUDA trace (no counters) of qwen4-gpu on Q4-08 p1 (one trace launch, stepwise replay, 16 greedy steps);
#      nisa01_hits.py: every launched kernel is a function of the manifest's sm_89 code.
# The verdict is the two checks'; the trace's f32 outputs and the .nsys-rep go only after PASS with receipts on disk.
# usage (from $LAB): setsid bash scratch/queue_20261206d.sh <package commit> <F commit, full>
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/queue_20261206d"; [ -e "$Q" ] && { echo "queue dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; FC=${2:?F commit}
F="$LAB/runs/q4/bin/astral-q4-${FC:0:8}"; RD="$LAB/runs/q4/refd_20261204T222613Z"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; B="$LAB/build/q4m0-target/release/build"; S="$LAB/src/q4m0"
PY="$LAB/venv-convert/bin/python"; CU="$LAB/toolchains/cuda-12.8/bin/cuobjdump"
MK="$LAB/scratch/nisa01_manifest.py"; HK="$LAB/scratch/nisa01_hits.py"
for x in "$F" "$PY" "$CU"; do [ -x "$x" ] || { log "missing $x"; log "RESULT not run"; exit 1; }; done
for x in "$MK" "$HK" "$RD/p1.ids"; do [ -s "$x" ] || { log "missing $x"; log "RESULT not run"; exit 1; }; done
command -v nsys > /dev/null || { log "no nsys"; log "RESULT not run"; exit 1; }
log "package $PC; F $FC $(sha256sum "$F" | cut -c1-16); waiting for queue 2026-12-06c"
while pgrep -f "^bash scratch/queue_20261206c.sh" > /dev/null; do sleep 30; done
gpu_idle() { local used; used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1); [ "$used" -lt 1024 ] || { log "GPU busy before $1: $used MiB used"; log "RESULT not run"; exit 1; }; }
g() { guard > "$Q/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
cd "$LAB" || exit 1
rcs=0
nice -n 10 "$PY" -I "$MK" "$F" "$B" "$S" --cuobjdump "$CU" --out "$Q/manifest.json" > "$Q/manifest.out" 2>&1; c=$?
log "M rc=$c: $(tail -1 "$Q/manifest.out")"; [ $c = 0 ] || rcs=1
g before
gpu_idle H
timeout 1800 nsys profile --trace=cuda --sample=none --cpuctxsw=none --force-overwrite true -o "$Q/p1" "$F" qwen4-gpu "$M" "$Q/g_p1" --generate 16 @"$RD/p1.ids" > "$Q/h.log" 2>&1; c=$?
log "H rc=$c: $(grep -v '^Generat\|^Processing\|^\[' "$Q/h.log" | tail -1)"; [ $c = 0 ] || rcs=1
g h
nsys stats --report cuda_gpu_kern_sum --format csv --output "$Q/kern" "$Q/p1.nsys-rep" > "$Q/stats.log" 2>&1; c=$?
K=$(ls "$Q"/kern*.csv 2>/dev/null | head -1)
log "stats rc=$c: ${K:-no csv}"; [ $c = 0 ] && [ -n "$K" ] || rcs=1
"$PY" -I "$HK" "$Q/manifest.json" "${K:-$Q/none.csv}" "$F" --out "$Q/hits.json" > "$Q/hits.out" 2>&1; cc=$?
V=$(tail -1 "$Q/hits.out"); { [ "$cc" = 0 ] && [ "$V" = PASS ] && [ "$rcs" = 0 ]; } || V=FAIL
sync
log "NISA-01 checks rc=$cc rcs=$rcs: $V"
if [ "$V" = PASS ] && [ -s "$Q/hits.json" ] && [ -s "$Q/manifest.json" ]; then
  rm -f "$Q"/g_p1.*.f32 "$Q/p1.nsys-rep" "$Q/p1.sqlite"
  log "trace outputs deleted (kernel summary csv kept)"
else
  log "all outputs kept ($V)"
fi
g after
log "RESULT NISA-01 manifest and symbol hits verdict $V"
log "QUEUE_DONE"

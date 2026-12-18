#!/usr/bin/env bash
# Q4-08 oracle with layer dumps: build commit C is already in src/q4m0 (scratch/q4build.sh); copy its binary, then run
# qwen4-ref (nice, CPU only) on the ids of an earlier ref run R, keeping every layer's output. The logits must equal R's.
# Heavy I/O: runs only while scratch/safe_io.sh allows it, and stops the run if a timing phase starts.
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
cd "$LAB" || exit 1
C=${1:?commit}; R=${2:?earlier ref run dir}
[ "$(git -C src/q4m0 rev-parse --short=8 HEAD)" = "$C" ] || { echo "src/q4m0 is not at $C" >&2; exit 1; }
B="$LAB/runs/q4/bin/astral-q4-$C"; cp -p "$LAB/build/q4m0-target/release/astral" "$B" || exit 1
O="$LAB/runs/q4/refd_$(date -u +%Y%m%dT%H%M%SZ)"; mkdir -p "$O" || exit 1
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$O/STATUS"; }
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"
log "binary $B sha256 $(sha256sum "$B" | cut -c1-64); ids from $R"
for f in "$R"/p[0-9].ids; do
  p=$(basename "$f" .ids); cp -p "$f" "$R/$p.txt" "$O/" || exit 1
  bash scratch/safe_io.sh || { log "timing phase: stopped before $p"; exit 2; }
  nice -n 19 "$B" qwen4-ref "$M" "$O/$p" @"$O/$p.ids" > "$O/$p.log" 2>&1 &
  P=$!
  while kill -0 $P 2>/dev/null; do
    bash scratch/safe_io.sh || { kill $P; log "timing phase: killed $p"; exit 2; }
    sleep 5
  done
  wait $P; c=$?
  a=$(sha256sum < "$O/$p.logits.f32" | cut -c1-64); b=$(sha256sum < "$R/$p.logits.f32" | cut -c1-64)
  log "$p rc=$c logits $([ "$a" = "$b" ] && echo identical || echo DIFFER) layers $(stat -c %s "$O/$p.layers.f32") bytes"
done
echo "$O" > "$LAB/runs/q4/LATEST_REFD"
log DONE

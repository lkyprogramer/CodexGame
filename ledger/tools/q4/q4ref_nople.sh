#!/usr/bin/env bash
# Negative control for the qwen4-ref vs llama.cpp agreement: rebuild at commit C and rerun the prompts of run dir R with --no-ple.
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
cd "$LAB" || exit 1
C=${1:?commit}; R=${2:?run dir}
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$R/STATUS"; }
bash scratch/safe_io.sh || { log "timing phase: not building"; exit 2; }
git -C src/q4m0 reset -q --hard && git -C src/q4m0 checkout -q --detach "$C" || exit 1
export CARGO_TARGET_DIR="$LAB/build/q4m0-target"
( cd src/q4m0 && nice -n 19 cargo build --release -j 2 -p astral-cli ) > "$R/build_nople.log" 2>&1 || { log "build failed"; tail -30 "$R/build_nople.log"; exit 1; }
B="$LAB/runs/q4/bin/astral-q4ref-$C"; cp -p "$CARGO_TARGET_DIR/release/astral" "$B"
log "no-ple binary $C $(sha256sum "$B" | cut -c1-64)"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"
for f in "$R"/p*.ids; do
  b=$(basename "$f" .ids)
  nice -n 19 "$B" qwen4-ref "$M" "$R/${b}_nople" --no-ple @"$f" > "$R/${b}_nople.log" 2>&1
  log "${b} --no-ple rc=$? $(tail -1 "$R/${b}_nople.log")"
done
rm -f "$R"/p*_nople.logits.f32
log NOPLE_DONE

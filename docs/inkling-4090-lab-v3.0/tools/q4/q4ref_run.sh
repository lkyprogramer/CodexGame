#!/usr/bin/env bash
# Build astral-cli at commit C in src/q4m0 (nice, non-timing phases only) and run qwen4-ref on the NVFP4 release (CPU only).
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
cd "$LAB" || exit 1
C=$1; shift
O="$LAB/runs/q4/ref_$(date -u +%Y%m%dT%H%M%SZ)"; mkdir -p "$O" "$LAB/runs/q4/bin" || exit 1
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$O/STATUS"; }
bash scratch/safe_io.sh || { log "timing phase: not building"; exit 2; }
git -C src/q4m0 reset -q --hard && git -C src/q4m0 checkout -q --detach "$C" || exit 1
export CARGO_TARGET_DIR="$LAB/build/q4m0-target"
( cd src/q4m0 && nice -n 19 cargo build --release -j 2 -p astral-cli ) > "$O/build.log" 2>&1 || { log "build failed"; tail -30 "$O/build.log"; exit 1; }
( cd src/q4m0 && nice -n 19 cargo clippy --release -j 2 -p astral-model -p astral-cli --all-targets ) > "$O/clippy.log" 2>&1
grep -B2 -A12 -E "qwen4/|cli/src/main.rs" "$O/clippy.log" | head -40
( cd src/q4m0 && cargo fmt -p astral-model -p astral-cli -- --check ) > "$O/fmt.log" 2>&1; log "fmt rc=$? clippy warnings in qwen4/cli: $(grep -cE 'qwen4/|cli/src/main.rs' "$O/clippy.log")"
B="$LAB/runs/q4/bin/astral-q4ref-$C"; cp -p "$CARGO_TARGET_DIR/release/astral" "$B"
log "binary $(sha256sum "$B" | cut -c1-64)"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; TOK="$MODELS/qwen4/qwen-qwen4-35b-a3b@849378c/tokenizer-compat/tokenizer.json"
i=0
for text in "$@"; do
  i=$((i+1))
  "$LAB/venv-q4/bin/python" -I -c 'import sys; from tokenizers import Tokenizer; print(" ".join(map(str, Tokenizer.from_file(sys.argv[1]).encode(sys.argv[2], add_special_tokens=False).ids)))' "$TOK" "$text" > "$O/p$i.ids" || exit 1
  printf '%s' "$text" > "$O/p$i.txt"
  log "p$i: $(wc -w < "$O/p$i.ids") tokens"
  nice -n 19 "$B" qwen4-ref "$M" "$O/p$i" @"$O/p$i.ids" > "$O/p$i.log" 2>&1 &
  P=$!; peak=0
  while kill -0 $P 2>/dev/null; do r=$(awk '/VmHWM/{print $2}' /proc/$P/status 2>/dev/null); [ -n "$r" ] && peak=$r; sleep 5; done
  wait $P; log "p$i rc=$? peak RSS ${peak} kB $(tail -1 "$O/p$i.log")"
done
log DONE

#!/usr/bin/env bash
# T53 follow-up: decode with the KV8 cache (ASTRAL_KV8=1) vs F16 K/V at lengths below 132K, where
# sessions default to F16. Plain and DFlash2 k = 7, 3 alternating rounds; one binary; numerics are
# not compared here (tokens equal count only). usage: t53_kv8.sh BIN
set -u
source "$HOME/inkling-lab-v3/env.sh"
AST=$1; A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"; DF="$MODELS/dflash2"
O=$(cat "$LAB/runs/t53/LATEST")/kv8; mkdir -p "$O"; guard || exit 3
sha256sum "$AST" > "$O/identity.txt"
for r in 1 2 3; do
  for L in 32768 65536 122624; do
    for m in f16 kv8; do
      [ $((r % 2)) = 0 ] && m=$([ $m = f16 ] && echo kv8 || echo f16)
      e=(X=1); [ $m = kv8 ] && e=(ASTRAL_KV8=1)
      env "${e[@]}" ASTRAL_CTX=$((L + 256)) "$AST" generate "$A1" 128 "@$(dirname "$O")/p$L.ids" > "$O/plain_${L}_${m}_$r.log" 2>&1; rc=$?
      env "${e[@]}" ASTRAL_CTX=$((L + 256)) ASTRAL_SPEC_REPS=1 ASTRAL_SPEC_NO_CHECK=1 "$AST" spec-generate "$A1" "$DF" 7 128 "@$(dirname "$O")/p$L.ids" > "$O/df2_${L}_${m}_$r.log" 2>&1; rc2=$?
      echo "$L $m $r plain rc=$rc $(grep -oE 'prompt [0-9]+ tok in [0-9.]+ s|decode 127 tok at [0-9.]+ tok/s' "$O/plain_${L}_${m}_$r.log" | tr '\n' ' ') df2 rc=$rc2 $(grep -oE 'decode 127 tok in [0-9.]+ s = [0-9.]+ tok/s; [0-9]+ rounds' "$O/df2_${L}_${m}_$r.log") peak $(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits) MiB" | tee -a "$O/kv8.txt"
    done
  done
done
guard || exit 3
echo KV8_DONE

#!/usr/bin/env bash
# T44: decode tok/s and prefill time at long context, f16 global KV (default) vs ASTRAL_KV8=1
# (e4m3 global K/V, one scale per position and kv head). Plain generate, 64 tokens after a
# T17-corpus prompt of L tokens, L = 1K / 32K / 128K (130944); peak GPU memory per run.
# usage: t44_long.sh
set -u
source "$HOME/inkling-lab-v3/env.sh"
A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"; AST="$LAB/src/astral/target/release/astral"; PY="$LAB/venv/bin/python"
O="$LAB/runs/t44/$(date -u +%Y%m%dT%H%M%SZ)-long"; mkdir -p "$O"; echo "$O" > "$LAB/runs/t44/LATEST_LONG"
guard || exit 3
ids() { "$PY" -I -c "import json,sys; print(' '.join(map(str, json.load(open(sys.argv[1]))[int(sys.argv[3]):int(sys.argv[3])+int(sys.argv[2])])))" "$LAB/runs/t17/inputs/ids.json" "$1" "$2"; }
for L in 1000 32768 130944; do
  off=$([ $L -le 1000 ] && echo 200000 || echo 0)
  for m in f16 kv8 f16 kv8; do
    e=(X=1); [ $m = kv8 ] && e=(ASTRAL_KV8=1)
    nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -lms 200 > "$O/$L.$m.mem" & MP=$!
    env "${e[@]}" ASTRAL_CTX=$((L + 128)) "$AST" generate "$A1" 64 $(ids $L $off) > "$O/$L.$m.log" 2>&1; rc=$?
    kill $MP; wait $MP 2>/dev/null
    echo "$L $m rc=$rc $(grep -iE "decode|tok/s" "$O/$L.$m.log" | tail -1) peak $(sort -n "$O/$L.$m.mem" | tail -1) MiB"
  done
done | tee "$O/summary.txt"
guard || exit 3

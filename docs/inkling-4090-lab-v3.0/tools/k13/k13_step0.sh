#!/usr/bin/env bash
# K13 step 0: ASTRAL_GEMM_F32=1 (prefill F32 projections as one deterministic sgemm) against the
# default, same binary. Prefill times, 5 alternations; then the full G2 with the flag exported
# (t16_g2.sh, fail-closed verdict). usage: k13_step0.sh
set -u
source "$HOME/inkling-lab-v3/env.sh"
A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"; AST="$LAB/src/astral/target/release/astral"; PY="$LAB/venv/bin/python"
ids() { "$PY" -I -c "import json,sys; print(' '.join(map(str, json.load(open(sys.argv[1]))[int(sys.argv[3]):int(sys.argv[3])+int(sys.argv[2])])))" "$LAB/runs/t17/inputs/ids.json" "$1" "$2"; }
guard || exit 3; sha256sum "$AST"
for i in 1 2 3 4 5; do for m in off on; do
  e=(X=1); [ $m = on ] && e=(ASTRAL_GEMM_F32=1)
  for n in 100 512 2048 32768; do echo "$i $m $n $(env "${e[@]}" ASTRAL_CTX=33000 "$AST" generate "$A1" 1 $(ids $n 100000) 2>&1 | grep -oE "prompt [0-9]+ tok in [0-9.]+ s")"; done
done; done
ASTRAL_GEMM_F32=1 bash "$LAB/pkg/tools/t16/t16_g2.sh"; rc=$?
guard || exit 3; exit $rc

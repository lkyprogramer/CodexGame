#!/usr/bin/env bash
# K13 step 0: prefill chunks of >= 1024 tokens run F32 projections as one deterministic sgemm
# (ASTRAL_GEMM_F32=0: off). Builds $LAB/src/astral, prefill times on / off in 3 alternations, then
# the full G2 on the default (t16_g2.sh, fail-closed verdict). results/timing_all.txt is the first
# round, with the GEMM at every length above 8 tokens. usage: k13_step0.sh
set -u
source "$HOME/inkling-lab-v3/env.sh"
A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"; AST="$LAB/src/astral/target/release/astral"; PY="$LAB/venv/bin/python"
ids() { "$PY" -I -c "import json,sys; print(' '.join(map(str, json.load(open(sys.argv[1]))[int(sys.argv[3]):int(sys.argv[3])+int(sys.argv[2])])))" "$LAB/runs/t17/inputs/ids.json" "$1" "$2"; }
guard || exit 3
( cd "$LAB/src/astral" && export ASTRAL_CUDA_ARCHS=89 NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc" CUDA_PATH="$LAB/toolchains/cuda-12.8" PATH="$LAB/toolchains/cuda-12.8/bin:$PATH" && set -o pipefail && nice -n 10 cargo build --release 2>&1 | grep -E "^error|Finished" ) || exit 1
guard || exit 3; sha256sum "$AST"
for i in 1 2 3; do for m in off on; do
  e=(X=1); [ $m = off ] && e=(ASTRAL_GEMM_F32=0)
  for n in 100 512 1024 2048 32768; do echo "$i $m $n $(env "${e[@]}" ASTRAL_CTX=33000 "$AST" generate "$A1" 1 $(ids $n 100000) 2>&1 | grep -oE "prompt [0-9]+ tok in [0-9.]+ s")"; done
done; done
bash "$LAB/pkg/tools/t16/t16_g2.sh"; rc=$?
guard || exit 3; exit $rc

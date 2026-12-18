#!/usr/bin/env bash
# K22-N1 step 0 exploration (k22n_s0_contract.json, "exploration"; the decision is G2), committed before it runs: eager
# nsys traces of cold prefill at 32,768 with one executable, default (f16 activations, arm f16) and ASTRAL_MMA_INT8=1
# (the existing int8-activation kernels, arm int8), each summarised by k22n_s0.py (per kernel and per GEMM family);
# traces are deleted once summarised.
# usage: k22n_s0.sh ASTRAL        (one GPU process at a time; about 8 min)
# v3.0.124: nsys records the kernels inside prefill's CUDA graphs only with --cuda-graph-trace=node (as k22a_s0.sh);
# without it queue y's traces had no kernel table and both summaries failed. K22N_ARMS (default "f16 int8") may add
# int8m2: ASTRAL_MMA_INT8=1 ASTRAL_MMA4I=0 (an executable with K22-N1 step 1's mma4i, run on its mma2 kernels).
set -u
source "$HOME/inkling-lab-v3/env.sh"
TOOLS=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd) || exit 1
AST=${1:?astral executable}
A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"
IDS="$LAB/runs/t53/20261201T034716Z/p32768.ids"
O="$LAB/runs/k22/n0_$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$O" && echo "$O" > "$LAB/runs/k22/LATEST_N0" || exit 1
echo "$O"
guard > "$O/guard_before.txt" 2>&1 || exit 3
{ sha256sum "$AST" "$TOOLS/k22n_s0.sh" "$TOOLS/k22n_s0.py" "$TOOLS/k22n_s0_contract.json" "$IDS"; nsys --version; } > "$O/identity.txt" 2>&1
for v in ${K22N_ARMS:-f16 int8}; do
  e=(env -u ASTRAL_KV8 -u ASTRAL_WARM_PREFILL -u ASTRAL_CTX -u ASTRAL_NO_PREFILL -u ASTRAL_MMA_INT8 -u ASTRAL_MMA_V1 -u ASTRAL_MMA4I -u ASTRAL_MMA4I_MIN ASTRAL_NO_GRAPH=1)
  case $v in int8) e+=(ASTRAL_MMA_INT8=1) ;; int8m2) e+=(ASTRAL_MMA_INT8=1 ASTRAL_MMA4I=0) ;; esac
  "${e[@]}" timeout 1200 nsys profile --trace=cuda --cuda-graph-trace=node --sample=none --cpuctxsw=none -f true -o "$O/n0_$v" "$AST" generate "$A1" 1 "@$IDS" > "$O/n0_$v.log" 2>&1
  echo "nsys $v rc=$? $(grep -m1 -oE 'prompt [0-9]+ tok in [0-9.]+ s' "$O/n0_$v.log") tok=$(grep '^tokens:' "$O/n0_$v.log" | sha256sum | cut -c1-16)" | tee -a "$O/STATUS"
  nice -n 10 nsys export --type sqlite -f true -o "$O/n0_$v.sqlite" "$O/n0_$v.nsys-rep" > "$O/export_$v.err" 2>&1 &&
    python3 -I "$TOOLS/k22n_s0.py" "$O/n0_$v.sqlite" > "$O/summary_$v.json" 2> "$O/analyse_$v.err"
  a=$?; echo "analyse $v rc=$a" | tee -a "$O/STATUS"
  [ "$a" = 0 ] && rm -f "$O/n0_$v.nsys-rep" "$O/n0_$v.sqlite"
done
guard > "$O/guard_after.txt" 2>&1 || exit 3
echo DONE >> "$O/STATUS"

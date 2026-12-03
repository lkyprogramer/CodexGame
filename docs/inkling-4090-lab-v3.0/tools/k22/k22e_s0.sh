#!/usr/bin/env bash
# K22-E exploration (k22e_contract.json, "exploration"; not a verdict), committed before it runs: eager nsys traces of
# cold prefill at 32,768 with the candidate under ASTRAL_Q8_MMA4=0 and ASTRAL_Q8_MMA4_MIN=0 / 256 (its default) / 300,
# each summarised by k22e_s0.py (per kernel and per Q8_0 GEMM grid); traces are deleted once summarised.
# usage: k22e_s0.sh CANDIDATE_ASTRAL        (one GPU process at a time; about 10 min)
# v3.0.124, before its first run: --cuda-graph-trace=node, without which nsys keeps no kernel of prefill's CUDA graphs
# (queue y's k22n_s0.sh traces had no kernel table).
set -u
source "$HOME/inkling-lab-v3/env.sh"
TOOLS=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd) || exit 1
AST=${1:?astral executable}
A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"
IDS="$LAB/runs/t53/20261201T034716Z/p32768.ids"
O="$LAB/runs/k22/e0_$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$O" && echo "$O" > "$LAB/runs/k22/LATEST_E0" || exit 1
echo "$O"
guard > "$O/guard_before.txt" 2>&1 || exit 3
{ sha256sum "$AST" "$TOOLS/k22e_s0.sh" "$TOOLS/k22e_s0.py" "$TOOLS/k22e_contract.json" "$IDS"; nsys --version; } > "$O/identity.txt" 2>&1
for v in off min0 min256 min300; do
  e=(env -u ASTRAL_KV8 -u ASTRAL_WARM_PREFILL -u ASTRAL_CTX -u ASTRAL_NO_PREFILL -u ASTRAL_Q8_MMA4 -u ASTRAL_Q8_MMA4_MIN ASTRAL_NO_GRAPH=1)
  case $v in off) e+=(ASTRAL_Q8_MMA4=0) ;; min*) e+=(ASTRAL_Q8_MMA4_MIN=${v#min}) ;; esac
  "${e[@]}" timeout 1200 nsys profile --trace=cuda --cuda-graph-trace=node --sample=none --cpuctxsw=none -f true -o "$O/e0_$v" "$AST" generate "$A1" 1 "@$IDS" > "$O/e0_$v.log" 2>&1
  echo "nsys $v rc=$? $(grep -m1 -oE 'prompt [0-9]+ tok in [0-9.]+ s' "$O/e0_$v.log") tok=$(grep '^tokens:' "$O/e0_$v.log" | sha256sum | cut -c1-16)" | tee -a "$O/STATUS"
  nice -n 10 nsys export --type sqlite -f true -o "$O/e0_$v.sqlite" "$O/e0_$v.nsys-rep" > "$O/export_$v.err" 2>&1 &&
    python3 -I "$TOOLS/k22e_s0.py" "$O/e0_$v.sqlite" > "$O/summary_$v.json" 2> "$O/analyse_$v.err"
  a=$?; echo "analyse $v rc=$a" | tee -a "$O/STATUS"
  [ "$a" = 0 ] && rm -f "$O/e0_$v.nsys-rep" "$O/e0_$v.sqlite"
done
guard > "$O/guard_after.txt" 2>&1 || exit 3
echo DONE >> "$O/STATUS"

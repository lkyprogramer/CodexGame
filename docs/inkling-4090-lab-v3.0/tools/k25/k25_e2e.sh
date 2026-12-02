#!/usr/bin/env bash
# K25 step 1b: end-to-end gates of the one-row NVFP4 expert kernel (k25_contract.json, amendment_after_kbench; written before any
# end-to-end run). Candidate: $LAB/scratch/k25 (fork k25-items1), ASTRAL_NVFP4_ITEMS1=1 vs unset.
# Gates:
#  ident  t45-diff (row 0 of a verify pass, baseline 8-row kernel, vs a decode step, one-row kernel), k 7, ASTRAL_NVFP4_ITEMS1=1:
#         f16 p = 1016 and 65528, KV8 p = 130936; rc 0 and "K25 nvfp4 items1 path taken" in each log.
#  sha    tools/t45/t45_sha.sh (speculative vs natural greedy) with the candidate and ASTRAL_NVFP4_ITEMS1=1: rc 0 and the marker.
#  tokens generate, n 1024, prompts 1024 and 65536 (f16): one token hash per prompt over both arms and all rounds; marker present
#         in every on log and absent from every off log.
#  speed  decode tok/s of the same runs, 3 rounds, arm order swapped in even rounds: median(on) - median(off) greater than the
#         larger max-min spread of the two arms, at 1024 and at 65536.
#  verdict  KEEP (go to step 2: default on in a branch, t16_g2.sh, then fork main) only if all hold; otherwise NO_BENEFIT.
#  report  nsys node trace, 1024 prompt, 64 tokens, both arms: per-call time of the NVFP4 expert kernels (not gated).
# usage: k25_e2e.sh <package tools dir on the 4090 holding t45/t45_sha.sh>
set -u
source "$HOME/inkling-lab-v3/env.sh"
T=${1:?tools dir}
AST="$LAB/scratch/k25/target/release/astral"; A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"; PY="$LAB/venv/bin/python"
O="$LAB/runs/k25/e2e_$(date -u +%Y%m%dT%H%M%SZ)"; mkdir -p "$O"; echo "$O" > "$LAB/runs/k25/LATEST_E2E"
MK='K25 nvfp4 items1 path taken'
ids() { "$PY" -I -c "import json,sys; print(' '.join(map(str, json.load(open(sys.argv[1]))[int(sys.argv[3]):int(sys.argv[3])+int(sys.argv[2])])))" "$LAB/runs/t17/inputs/ids.json" "$1" "$2"; }
guard > "$O/guard_before.txt" 2>&1 || exit 3
{ sha256sum "$AST" "$A1" "$T/t45/t45_sha.sh" "$0"; git -C "$LAB/scratch/k25" log --oneline -1; date -u +%FT%TZ; } > "$O/identity.txt"
for L in 1024 65536 130944; do ids $L 0 > "$O/p$L.ids"; done
rc=0
for c in "f16 1016 p1024.ids" "f16 65528 p65536.ids" "kv8 130936 p130944.ids"; do set -- $c
  e=(X=1); [ $1 = kv8 ] && e=(ASTRAL_KV8=1)
  env "${e[@]}" ASTRAL_NVFP4_ITEMS1=1 timeout 900 "$AST" t45-diff "$A1" $2 7 "@$O/$3" > "$O/t45_$1_$2.txt" 2>&1; r=$?
  echo "diff $1 p=$2 rc=$r marker=$(grep -c "$MK" "$O/t45_$1_$2.txt") $(tail -1 "$O/t45_$1_$2.txt" | cut -c1-120)"
done 2>&1 | tee "$O/ident.txt"
grep -qE "rc=[1-9]|marker=0" "$O/ident.txt" && rc=1
ASTRAL_NVFP4_ITEMS1=1 ASTRAL_T45_CANDIDATE="$AST" ASTRAL_NUMERIC_RUN_ROOT="$O/num" bash "$T/t45/t45_sha.sh" > "$O/sha.txt" 2>&1; r=$?
m=$(grep -rc "$MK" "$O/num" 2>/dev/null | awk -F: '{s+=$2} END {print s+0}')
echo "sha rc=$r marker=$m $(tail -2 "$O/sha.txt" | tr '\n' ' ' | cut -c1-200)" | tee -a "$O/ident.txt"
{ [ $r = 0 ] && [ "$m" -ge 1 ]; } || rc=1
run() {
  local arm=$1 L=$2 n=$3 i=$4; local h=(X=1)
  [ $arm = on ] && h=(ASTRAL_NVFP4_ITEMS1=1)
  local log="$O/gen_${L}_${n}_${arm}_${i}.log"
  env "${h[@]}" timeout 600 "$AST" generate "$A1" $n "@$O/p$L.ids" > "$log" 2>&1; local r=$?
  echo "$i $arm $L $n rc=$r $(grep -oE 'prompt [0-9]+ tok in [0-9.]+ s; decode [0-9]+ tok at [0-9.]+ tok/s' "$log") marker=$(grep -c "$MK" "$log") tok=$(grep '^tokens:' "$log" | sha256sum | cut -c1-16)"
}
for i in 1 2 3; do
  order=(off on); [ $((i % 2)) = 0 ] && order=(on off)
  for L in 1024 65536; do for arm in "${order[@]}"; do run $arm $L 1024 $i; done; done
done | tee "$O/req.txt"
for arm in off on; do
  h=(X=1); [ $arm = on ] && h=(ASTRAL_NVFP4_ITEMS1=1)
  env "${h[@]}" timeout 900 nsys profile --trace=cuda --cuda-graph-trace=node --sample=none --cpuctxsw=none -f true -o "$O/ns_1024_$arm" "$AST" generate "$A1" 64 "@$O/p1024.ids" > "$O/ns_1024_$arm.log" 2>&1; echo "nsys 1024 $arm rc=$?"
  nsys stats -r cuda_gpu_kern_sum -f csv -o "$O/ns_1024_$arm" "$O/ns_1024_$arm.nsys-rep" > /dev/null 2>&1
  rm -f "$O/ns_1024_$arm.nsys-rep" "$O/ns_1024_$arm.sqlite"
done 2>&1 | tee "$O/ns.txt"
guard > "$O/guard_after.txt" 2>&1 || { echo "guard_after rc=3"; exit 3; }
echo "ident_sha $([ $rc = 0 ] && echo PASS || echo FAIL)" | tee -a "$O/ident.txt"
echo K25_E2E_DONE

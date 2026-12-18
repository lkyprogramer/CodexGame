#!/usr/bin/env bash
# K25 step 1c (v3.0.78, written before it runs): replication of k25_e2e.sh on the final default-on binary ($LAB/scratch/k25 at
# fork 43de30f, ASTRAL_NVFP4_ITEMS1 on unless =0), after review found that v1 of k25_e2e_sum.py accepted forged receipts.
# Same cells, order, thresholds and output names as k25_e2e.sh; only the arms are spelled for the default-on binary:
#  off = ASTRAL_NVFP4_ITEMS1=0, on = variable unset (the default); t45-diff and t45_sha.sh run with the default.
# Judge: k25_e2e_sum.py v2 (validates every receipt against the raw files, then the unchanged gates). Adoption needs KEEP here.
# usage: k25_e2e2.sh <package tools dir on the 4090 holding t45/t45_sha.sh>
set -u
source "$HOME/inkling-lab-v3/env.sh"
T=${1:?tools dir}
AST="$LAB/scratch/k25/target/release/astral"; A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"; PY="$LAB/venv/bin/python"
O="$LAB/runs/k25/e2e2_$(date -u +%Y%m%dT%H%M%SZ)"; mkdir -p "$O"; echo "$O" > "$LAB/runs/k25/LATEST_E2E2"
MK='K25 nvfp4 items1 path taken'
ids() { "$PY" -I -c "import json,sys; print(' '.join(map(str, json.load(open(sys.argv[1]))[int(sys.argv[3]):int(sys.argv[3])+int(sys.argv[2])])))" "$LAB/runs/t17/inputs/ids.json" "$1" "$2"; }
guard > "$O/guard_before.txt" 2>&1 || exit 3
{ sha256sum "$AST" "$A1" "$T/t45/t45_sha.sh" "$0"; git -C "$LAB/scratch/k25" log --oneline -1; date -u +%FT%TZ; } > "$O/identity.txt"
for L in 1024 65536 130944; do ids $L 0 > "$O/p$L.ids"; done
rc=0
for c in "f16 1016 p1024.ids" "f16 65528 p65536.ids" "kv8 130936 p130944.ids"; do set -- $c
  e=(X=1); [ $1 = kv8 ] && e=(ASTRAL_KV8=1)
  env -u ASTRAL_NVFP4_ITEMS1 "${e[@]}" timeout 900 "$AST" t45-diff "$A1" $2 7 "@$O/$3" > "$O/t45_$1_$2.txt" 2>&1; r=$?
  echo "diff $1 p=$2 rc=$r marker=$(grep -c "$MK" "$O/t45_$1_$2.txt") $(tail -1 "$O/t45_$1_$2.txt" | cut -c1-120)"
done 2>&1 | tee "$O/ident.txt"
grep -qE "rc=[1-9]|marker=0" "$O/ident.txt" && rc=1
env -u ASTRAL_NVFP4_ITEMS1 ASTRAL_T45_CANDIDATE="$AST" ASTRAL_NUMERIC_RUN_ROOT="$O/num" bash "$T/t45/t45_sha.sh" > "$O/sha.txt" 2>&1; r=$?
m=$(grep -rc "$MK" "$O/num" 2>/dev/null | awk -F: '{s+=$2} END {print s+0}')
echo "sha rc=$r marker=$m $(tail -2 "$O/sha.txt" | tr '\n' ' ' | cut -c1-200)" | tee -a "$O/ident.txt"
{ [ $r = 0 ] && [ "$m" -ge 1 ]; } || rc=1
run() {
  local arm=$1 L=$2 n=$3 i=$4; local h=(ASTRAL_NVFP4_ITEMS1=0)
  [ $arm = on ] && h=(X=1)
  local log="$O/gen_${L}_${n}_${arm}_${i}.log"
  env -u ASTRAL_NVFP4_ITEMS1 "${h[@]}" timeout 600 "$AST" generate "$A1" $n "@$O/p$L.ids" > "$log" 2>&1; local r=$?
  echo "$i $arm $L $n rc=$r $(grep -oE 'prompt [0-9]+ tok in [0-9.]+ s; decode [0-9]+ tok at [0-9.]+ tok/s' "$log") marker=$(grep -c "$MK" "$log") tok=$(grep '^tokens:' "$log" | sha256sum | cut -c1-16)"
}
for i in 1 2 3; do
  order=(off on); [ $((i % 2)) = 0 ] && order=(on off)
  for L in 1024 65536; do for arm in "${order[@]}"; do run $arm $L 1024 $i; done; done
done | tee "$O/req.txt"
for arm in off on; do
  h=(ASTRAL_NVFP4_ITEMS1=0); [ $arm = on ] && h=(X=1)
  env -u ASTRAL_NVFP4_ITEMS1 "${h[@]}" timeout 900 nsys profile --trace=cuda --cuda-graph-trace=node --sample=none --cpuctxsw=none -f true -o "$O/ns_1024_$arm" "$AST" generate "$A1" 64 "@$O/p1024.ids" > "$O/ns_1024_$arm.log" 2>&1; echo "nsys 1024 $arm rc=$?"
  nsys stats -r cuda_gpu_kern_sum -f csv -o "$O/ns_1024_$arm" "$O/ns_1024_$arm.nsys-rep" > /dev/null 2>&1
  rm -f "$O/ns_1024_$arm.nsys-rep" "$O/ns_1024_$arm.sqlite"
done 2>&1 | tee "$O/ns.txt"
guard > "$O/guard_after.txt" 2>&1 || { echo "guard_after rc=3"; exit 3; }
echo "ident_sha $([ $rc = 0 ] && echo PASS || echo FAIL)" | tee -a "$O/ident.txt"
"$PY" -I "$T/k25/k25_e2e_sum.py" "$O" > "$O/summary.txt" 2>&1; echo "sum rc=$?" | tee "$O/sum_status.txt"
echo K25_E2E2_DONE

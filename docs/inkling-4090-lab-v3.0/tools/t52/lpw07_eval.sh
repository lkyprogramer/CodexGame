#!/usr/bin/env bash
# T52 LPW07 H1 confirmation, evaluation (lpw07_contract.json), committed before the sealed set is opened. Gates first
# (sealed code golds in the sandbox; zero-B identity at R1 / R3 and t45_sha of the sidecar; W31 seed 1 on 16 LPW03 dev
# problems: HF fidelity and visibility); a failed gate stops. Then the 768 sealed problems at R_E 3 for B0 and the six
# LoRAs, the B0 repeat, R_E 1 for all seven, and the verdict.
# usage: lpw07_eval.sh SIDECAR_ASTRAL FORK_COMMIT TRAIN_DIR GEN_DIR
set -u
source "$HOME/inkling-lab-v3/env.sh"
TOOLS=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd) || exit 1
AST=${1:?sidecar executable}; FORK=${2:?fork commit}; TR=${3:?training run}; GEN=${4:?teacher generation run}
MODEL="$MODELS/varloop-native"; HF="$LAB/venv-train/bin/python"
O="$LAB/runs/t52/lpw07eval_$(date -u +%Y%m%dT%H%M%SZ)"; mkdir -p "$O" && echo "$O" > "$LAB/runs/t52/LATEST_LPW07_EVAL" || exit 1
echo "$O"
[ -x "$AST" ] || { echo "missing executable" | tee -a "$O/STATUS"; exit 1; }
for s in 1 2 3; do for a in S11 W31; do [ -f "$TR/$a-s$s/lora.safetensors" ] || { echo "missing LoRA $a-s$s" | tee -a "$O/STATUS"; exit 1; }; done; done
guard > "$O/guard_before.txt" 2>&1 || exit 3
sha256sum "$AST" "$TOOLS/lpw07_eval.py" "$TOOLS/lpw07_eval.sh" "$TOOLS/lpw07_gen.py" "$TOOLS/lpw03_gen.py" "$TOOLS/lpw03_eval.py" "$TOOLS/lpw07_contract.json" \
  "$TOOLS/lpw07_seal.json" "$TOOLS/lpw_data3.py" "$TOOLS/lpw_data2.py" "$TR"/*-s?/lora.safetensors > "$O/identity.txt"
G="$O/gates.txt"
nice -n 10 "$HF" -I "$TOOLS/lpw07_gen.py" goldcheck > "$O/goldcheck.log" 2>&1; tail -1 "$O/goldcheck.log" | tee -a "$G"
grep -q "^goldcheck: .*-> PASS$" "$G" || { echo "sealed code gold check failed" | tee -a "$O/STATUS"; exit 1; }
"$HF" -I "$TOOLS/lpw03_eval.py" zero "$O/zero.safetensors" > "$O/zero.log" 2>&1 || { echo "zero sidecar not written" | tee -a "$O/STATUS"; exit 1; }
"$HF" -I - "$LAB/runs/t17/inputs/ids.json" "$O/m.tsv" <<'E'
import json, sys
ids = json.load(open(sys.argv[1]))
open(sys.argv[2], "w").write("z\t256,1024,2048\t" + " ".join(map(str, ids[:2048])) + "\n")
E
for r in 1 3; do
  for arm in none zero; do
    e=(ASTRAL_PASSES=$r ASTRAL_DUMP_KINDS=prefill,decode); [ $arm = zero ] && e+=(ASTRAL_LORA="$O/zero.safetensors")
    mkdir -p "$O/dump_r${r}_$arm"
    env "${e[@]}" timeout 900 "$AST" dump-final-logits "$MODEL" "$O/m.tsv" "$O/dump_r${r}_$arm" > "$O/dump_r${r}_$arm.log" 2>&1 || echo "dump R$r $arm rc=$?" >> "$O/STATUS"
  done
  n=0; bad=0
  for f in "$O/dump_r${r}_none"/*.f32; do [ -f "$f" ] || continue; n=$((n + 1)); cmp -s "$f" "$O/dump_r${r}_zero/$(basename "$f")" || bad=$((bad + 1)); done
  grep -q "ASTRAL_LORA: rank" "$O/dump_r${r}_zero.log" || bad=$((bad + 1000))
  [ "$n" -ge 5 ] || bad=$((bad + 100))
  echo "zero R$r: $n files, $bad differ" | tee -a "$G"
done
rm -rf "$O"/dump_r*_none "$O"/dump_r*_zero
ASTRAL_T45_CANDIDATE="$AST" ASTRAL_NUMERIC_RUN_ROOT="$O/numeric" bash "$TOOLS/../t45/t45_sha.sh" > "$O/t45_sha.out" 2>&1
echo "t45 rc=$?" | tee -a "$G"
grep -qE "^zero R1: [0-9]+ files, 0 differ$" "$G" && grep -qE "^zero R3: [0-9]+ files, 0 differ$" "$G" && grep -qx "t45 rc=0" "$G" || { echo "sidecar identity gate failed" | tee -a "$O/STATUS"; exit 1; }
WL1="$TR/W31-s1/lora.safetensors"
d="$O/W31s1_dev16_r3"; mkdir -p "$d"
{ "$HF" -I "$TOOLS/lpw03_gen.py" identity "$AST" "$FORK" "$MODEL" "$d" > "$d/identity.log" 2>&1 &&
  LPW03_SPLITS=dev LPW03_LIMIT=4 LPW03_LORA="$WL1" "$HF" -I "$TOOLS/lpw03_gen.py" gen "$AST" "$MODEL" "$d" 3 > "$d/gen.log" 2>&1 &&
  LPW03_SPLITS=dev LPW03_LIMIT=4 nice -n 10 "$HF" -I "$TOOLS/lpw03_gen.py" score "$d" > "$d/score.log" 2>&1; } || { echo "run W31s1_dev16_r3 failed" | tee -a "$O/STATUS"; exit 1; }
guard > /dev/null 2>&1 || exit 3
"$HF" -I "$TOOLS/lpw03_eval.py" fidelity "$MODEL" "$WL1" "$d/scored_r3.jsonl" "$O/fidelity.json" > "$O/fidelity.log" 2>&1
tail -1 "$O/fidelity.log" | tee -a "$G"
"$HF" -I "$TOOLS/lpw03_eval.py" visible "$d/scored_r3.jsonl" "$GEN/scored_r3.jsonl" | tee -a "$G"
grep -q "^fidelity: .*-> PASS$" "$G" && grep -q "^visible: .*-> PASS$" "$G" || { echo "sidecar fidelity / visibility gate failed" | tee -a "$O/STATUS"; exit 1; }
run() {  # name limit lora passes   (sealed set)
  local d="$O/$1"; mkdir -p "$d"
  guard > /dev/null 2>&1 || exit 3
  "$HF" -I "$TOOLS/lpw03_gen.py" identity "$AST" "$FORK" "$MODEL" "$d" > "$d/identity.log" 2>&1 || return 1
  LPW03_LIMIT=$2 LPW03_LORA=$3 "$HF" -I "$TOOLS/lpw07_gen.py" gen "$AST" "$MODEL" "$d" "$4" > "$d/gen.log" 2>&1 || return 1
  LPW03_LIMIT=$2 nice -n 10 "$HF" -I "$TOOLS/lpw07_gen.py" score "$d" > "$d/score.log" 2>&1 || return 1
  echo "run $1 $(wc -l < "$d/scored_r$4.jsonl") scored" | tee -a "$O/STATUS"
}
lora() { case $1 in B0) echo "" ;; *) echo "$TR/${1%s?}-s${1: -1}/lora.safetensors" ;; esac; }
ORDER="B0 S11s1 W31s1 S11s2 W31s2 S11s3 W31s3"
for m in $ORDER; do run "${m}_r3" 0 "$(lora $m)" 3 || echo "run ${m}_r3 failed" | tee -a "$O/STATUS"; done
run B0_rep_r3 8 "" 3 || echo "run B0_rep_r3 failed" | tee -a "$O/STATUS"
for m in $ORDER; do run "${m}_r1" 0 "$(lora $m)" 1 || echo "run ${m}_r1 failed" | tee -a "$O/STATUS"; done
guard > "$O/guard_after.txt" 2>&1 || exit 3
"$HF" -I "$TOOLS/lpw07_eval.py" sum "$O" "$TR" > "$O/summary.txt" 2>&1; r=$?
echo "sum rc=$r $(tail -1 "$O/summary.txt")" | tee -a "$O/STATUS"
cat "$O/summary.txt"
echo DONE >> "$O/STATUS"
exit $r

#!/usr/bin/env bash
# T52 LPW03 evaluation (lpw03_contract.json), committed before it runs. Sidecar gates first (zero-B identity of
# prefill logits at R1 / R3, t45_sha, then W31 on 16 dev problems: HF fidelity and visibility); a failed gate stops.
# Then the screen split at R_E 1 / 3 for B0, E-S11, E-W31, dev at R_E 3 for both arms, the B0 repeat, and the verdict.
# usage: lpw03_eval.sh SIDECAR_ASTRAL FORK_COMMIT TRAIN_DIR GEN_DIR
set -u
source "$HOME/inkling-lab-v3/env.sh"
TOOLS=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd) || exit 1
AST=${1:?sidecar executable}; FORK=${2:?fork commit}; TR=${3:?training run}; GEN=${4:?teacher generation run}
MODEL="$MODELS/varloop-native"; HF="$LAB/venv-train/bin/python"
O="$LAB/runs/t52/eval_$(date -u +%Y%m%dT%H%M%SZ)"; mkdir -p "$O" && echo "$O" > "$LAB/runs/t52/LATEST_EVAL" || exit 1
echo "$O"
[ -x "$AST" ] && [ -f "$TR/E-S11/lora.safetensors" ] && [ -f "$TR/E-W31/lora.safetensors" ] || { echo "missing executable or LoRA" | tee -a "$O/STATUS"; exit 1; }
guard > "$O/guard_before.txt" 2>&1 || exit 3
sha256sum "$AST" "$TOOLS/lpw03_eval.py" "$TOOLS/lpw03_eval.sh" "$TOOLS/lpw03_gen.py" "$TOOLS/lpw03_contract.json" "$TR"/E-*/lora.safetensors > "$O/identity.txt"
G="$O/gates.txt"
# zero-B identity: prefill logits of three prefixes and the decode path after the first (graph replay) at R1 and R3,
# with and without the zero sidecar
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
run() {  # name splits limit lora passes
  local d="$O/$1"; mkdir -p "$d"
  "$HF" -I "$TOOLS/lpw03_gen.py" identity "$AST" "$FORK" "$MODEL" "$d" > "$d/identity.log" 2>&1 || return 1
  LPW03_SPLITS=$2 LPW03_LIMIT=$3 LPW03_LORA=$4 "$HF" -I "$TOOLS/lpw03_gen.py" gen "$AST" "$MODEL" "$d" "$5" > "$d/gen.log" 2>&1 || return 1
  LPW03_SPLITS=$2 LPW03_LIMIT=$3 nice -n 10 "$HF" -I "$TOOLS/lpw03_gen.py" score "$d" > "$d/score.log" 2>&1 || return 1
  echo "run $1 $(wc -l < "$d/scored_r$5.jsonl") scored" | tee -a "$O/STATUS"
}
WL="$TR/E-W31/lora.safetensors"; SL="$TR/E-S11/lora.safetensors"
run W31_dev16_r3 dev 4 "$WL" 3 || { echo "run W31_dev16_r3 failed" | tee -a "$O/STATUS"; exit 1; }
guard > /dev/null 2>&1 || exit 3
"$HF" -I "$TOOLS/lpw03_eval.py" fidelity "$MODEL" "$WL" "$O/W31_dev16_r3/scored_r3.jsonl" "$O/fidelity.json" > "$O/fidelity.log" 2>&1
tail -1 "$O/fidelity.log" | tee -a "$G"
"$HF" -I "$TOOLS/lpw03_eval.py" visible "$O/W31_dev16_r3/scored_r3.jsonl" "$GEN/scored_r3.jsonl" | tee -a "$G"
grep -q "^fidelity: .*-> PASS$" "$G" && grep -q "^visible: .*-> PASS$" "$G" || { echo "sidecar fidelity / visibility gate failed" | tee -a "$O/STATUS"; exit 1; }
for a in B0 S11 W31; do
  l=""; [ $a = S11 ] && l="$SL"; [ $a = W31 ] && l="$WL"
  for r in 1 3; do run "${a}_r$r" screen 0 "$l" "$r" || echo "run ${a}_r$r failed" | tee -a "$O/STATUS"; done
done
run W31_dev_r3 dev 0 "$WL" 3 || echo "run W31_dev_r3 failed" | tee -a "$O/STATUS"
run S11_dev_r3 dev 0 "$SL" 3 || echo "run S11_dev_r3 failed" | tee -a "$O/STATUS"
run B0_rep_r3 screen 8 "" 3 || echo "run B0_rep_r3 failed" | tee -a "$O/STATUS"
guard > "$O/guard_after.txt" 2>&1 || exit 3
"$HF" -I "$TOOLS/lpw03_eval.py" sum "$O" "$TR" > "$O/summary.txt" 2>&1; r=$?
echo "sum rc=$r $(tail -1 "$O/summary.txt")" | tee -a "$O/STATUS"
cat "$O/summary.txt"
echo DONE >> "$O/STATUS"
exit $r

#!/usr/bin/env bash
# K22-A step 1 (k22a_s1_contract.json), committed before it runs: identity of prefill logits (base vs candidate),
# selftest and t45_sha of the candidate, then prefill timing; verdict by k22a_s1_sum.py.
# usage: k22a_s1.sh BASE_ASTRAL CANDIDATE_ASTRAL     (K22A_CONTRACT: the frozen contract recorded in identity.txt;
#        default k22a_s1_contract.json, step 1b passes k22a_s1b_contract.json)
set -u
source "$HOME/inkling-lab-v3/env.sh"
TOOLS=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd) || exit 1
BASE=${1:?base executable}; CAND=${2:?candidate executable}
A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"; PY="$LAB/venv/bin/python"
O="$LAB/runs/k22/s1_$(date -u +%Y%m%dT%H%M%SZ)"; mkdir -p "$O" && echo "$O" > "$LAB/runs/k22/LATEST_S1" || exit 1
echo "$O"
[ -x "$BASE" ] && [ -x "$CAND" ] || { echo "missing executable" >&2; exit 1; }
guard > "$O/guard_before.txt" 2>&1 || exit 3
{ sha256sum "$BASE" "$CAND" "$A1" "$TOOLS/k22a_s1.sh" "$TOOLS/k22a_s1_sum.py" "${K22A_CONTRACT:-$TOOLS/k22a_s1_contract.json}"; date -u +%FT%TZ; } > "$O/identity.txt"
"$PY" -I - "$LAB/runs/t17/inputs/ids.json" "$O" <<'E'
import json, sys
ids = json.load(open(sys.argv[1]))
def line(name, lens, n):
    return name + "\t" + ",".join(map(str, lens)) + "\t" + " ".join(map(str, ids[:n]))
open(sys.argv[2] + "/m_f16.tsv", "w").write(line("f16", [2048, 4097, 32768, 65536], 65536) + "\n")
open(sys.argv[2] + "/m_kv8.tsv", "w").write(line("kv8", [65537, 130944, 200704], 200704) + "\n")
for L in (32768, 130944, 200704):
    open(sys.argv[2] + "/p%d.ids" % L, "w").write(" ".join(map(str, ids[:L])) + "\n")
E
for mode in f16 kv8; do
  e=(X=1); [ $mode = kv8 ] && e=(ASTRAL_KV8=1)
  for arm in base cand; do
    B=$BASE; [ $arm = cand ] && B=$CAND
    mkdir -p "$O/as_${mode}_$arm"
    env "${e[@]}" ASTRAL_DUMP_KINDS=prefill timeout 1200 "$B" dump-final-logits "$A1" "$O/m_${mode}.tsv" "$O/as_${mode}_$arm" > "$O/as_${mode}_$arm.log" 2>&1; echo "$mode $arm rc=$?"
  done
  n=0; bad=0
  for f in "$O/as_${mode}_base"/*.f32; do n=$((n + 1)); cmp -s "$f" "$O/as_${mode}_cand/$(basename "$f")" || bad=$((bad + 1)); done
  echo "ident $mode: $n files, $bad differ"
done > "$O/ident.txt" 2>&1; cat "$O/ident.txt"
timeout 900 "$CAND" selftest > "$O/selftest.txt" 2>&1; echo "selftest rc=$? $(tail -1 "$O/selftest.txt")" | tee "$O/checks.txt"
ASTRAL_T45_CANDIDATE="$CAND" ASTRAL_NUMERIC_RUN_ROOT="$O/numeric" bash "$TOOLS/../t45/t45_sha.sh" > "$O/t45_sha.out" 2>&1; echo "t45 rc=$?" | tee -a "$O/checks.txt"
guard || exit 3
run() { local arm=$1 L=$2 i=$3; local e=(X=1) B=$BASE; [ $arm = cand ] && B=$CAND; [ $L != 32768 ] && e=(ASTRAL_KV8=1)
  local log="$O/t_${L}_${arm}_$i.log"
  env "${e[@]}" timeout 900 "$B" generate "$A1" 2 "@$O/p$L.ids" > "$log" 2>&1
  echo "$i $arm $L rc=$? $(grep -oE 'prompt [0-9]+ tok in [0-9.]+ s' "$log") tok=$(grep '^tokens:' "$log" | sha256sum | cut -c1-16)"
}
for i in 1 2 3; do order=(base cand); [ $((i % 2)) = 0 ] && order=(cand base)
  for L in 32768 130944 200704; do for a in "${order[@]}"; do run $a $L $i; done; done
done | tee "$O/time.txt"
guard > "$O/guard_after.txt" 2>&1 || exit 3
rm -rf "$O"/as_*_base "$O"/as_*_cand
"$PY" -I "$TOOLS/k22a_s1_sum.py" "$O" > "$O/report.txt" 2>&1; r=$?
cat "$O/report.txt"
echo DONE >> "$O/STATUS"
exit $r

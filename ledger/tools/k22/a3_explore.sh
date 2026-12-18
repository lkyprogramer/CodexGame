#!/usr/bin/env bash
# K22-A3 exploration (k22a3_contract.json "exploration"; no gate), committed before it runs: KV8 prefill logits identity
# of the candidate's ASTRAL_ATTN_Q=f and =0 kernels against the base, 3 alternating timing rounds of the three kernels,
# and eager nsys of the candidate (default and Q=f) for the attention kernel time.
# usage: a3_explore.sh BASE_ASTRAL CANDIDATE_ASTRAL
set -u
source "$HOME/inkling-lab-v3/env.sh"
TOOLS=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd) || exit 1
BASE=${1:?base executable}; CAND=${2:?candidate executable}
A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"; PY="$LAB/venv/bin/python"
O="$LAB/runs/k22/a3x_$(date -u +%Y%m%dT%H%M%SZ)"; mkdir -p "$O" && echo "$O" > "$LAB/runs/k22/LATEST_A3X" || exit 1
echo "$O"
guard > "$O/guard_before.txt" 2>&1 || exit 3
{ sha256sum "$BASE" "$CAND" "$TOOLS/a3_explore.sh"; date -u +%FT%TZ; } > "$O/identity.txt"
"$PY" -I - "$LAB/runs/t17/inputs/ids.json" "$O" <<'E'
import json, sys
ids = json.load(open(sys.argv[1]))
open(sys.argv[2] + "/m_kv8.tsv", "w").write("kv8\t" + ",".join(map(str, [65537, 130944, 200704])) + "\t" + " ".join(map(str, ids[:200704])) + "\n")
for L in (130944, 200704):
    open(sys.argv[2] + "/p%d.ids" % L, "w").write(" ".join(map(str, ids[:L])) + "\n")
E
dump() { mkdir -p "$O/as_$1"; env ASTRAL_KV8=1 ASTRAL_DUMP_KINDS=prefill $2 timeout 1200 "$3" dump-final-logits "$A1" "$O/m_kv8.tsv" "$O/as_$1" > "$O/as_$1.log" 2>&1; echo "dump $1 rc=$?"; }
{
  dump base X=1 "$BASE"
  dump q0 ASTRAL_ATTN_Q=0 "$CAND"
  dump qf ASTRAL_ATTN_Q=f "$CAND"
  for a in q0 qf; do
    n=0; bad=0
    for f in "$O/as_base"/*.f32; do n=$((n + 1)); cmp -s "$f" "$O/as_$a/$(basename "$f")" || bad=$((bad + 1)); done
    echo "ident kv8 $a: $n files, $bad differ"
  done
} > "$O/ident.txt" 2>&1; cat "$O/ident.txt"
rm -rf "$O"/as_base "$O"/as_q0 "$O"/as_qf
guard || exit 3
run() { local arm=$1 L=$2 i=$3 e=(ASTRAL_KV8=1)
  case $arm in q0) e+=(ASTRAL_ATTN_Q=0) ;; qf) e+=(ASTRAL_ATTN_Q=f) ;; esac
  local log="$O/t_${L}_${arm}_$i.log"
  env "${e[@]}" timeout 900 "$CAND" generate "$A1" 2 "@$O/p$L.ids" > "$log" 2>&1
  echo "$i $arm $L rc=$? $(grep -oE 'prompt [0-9]+ tok in [0-9.]+ s' "$log") tok=$(grep '^tokens:' "$log" | sha256sum | cut -c1-16)"
}
for i in 1 2 3; do order=(q0 qf q128); [ $i = 2 ] && order=(q128 qf q0); [ $i = 3 ] && order=(qf q0 q128)
  for L in 130944 200704; do for a in "${order[@]}"; do run $a $L $i; done; done
done | tee "$O/time.txt"
guard || exit 3
for v in default f; do
  e=(X=1); [ $v = f ] && e=(ASTRAL_ATTN_Q=f)
  env "${e[@]}" K22A_LENGTHS="130944 204800" bash "$TOOLS/k22a_s0.sh" "$CAND" 2231cb1 > "$O/prof_$v.out" 2>&1
  echo "profile $v rc=$? run $(cat "$LAB/runs/k22/LATEST_S0")" | tee -a "$O/STATUS"
done
guard > "$O/guard_after.txt" 2>&1 || exit 3
echo DONE >> "$O/STATUS"

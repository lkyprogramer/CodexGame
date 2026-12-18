#!/usr/bin/env bash
# K22-P exploration (k22p_contract.json "exploration"; no gate), committed before it runs: 3 alternating timing
# rounds at 32,768 and 130,944 of the base, the base with ASTRAL_Q8_MMA4_MIN=128 (wk, wv on mma4 one by one), the
# candidate and the candidate with ASTRAL_Q8_GROUP=0; then eager nsys of the candidate at 32,768 and 204,800.
# usage: p_explore.sh BASE_ASTRAL CANDIDATE_ASTRAL
set -u
source "$HOME/inkling-lab-v3/env.sh"
TOOLS=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd) || exit 1
BASE=${1:?base executable}; CAND=${2:?candidate executable}
A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"; PY="$LAB/venv/bin/python"
O="$LAB/runs/k22/px_$(date -u +%Y%m%dT%H%M%SZ)"; mkdir -p "$O" && echo "$O" > "$LAB/runs/k22/LATEST_PX" || exit 1
echo "$O"
guard > "$O/guard_before.txt" 2>&1 || exit 3
{ sha256sum "$BASE" "$CAND" "$TOOLS/p_explore.sh"; date -u +%FT%TZ; } > "$O/identity.txt"
"$PY" -I - "$LAB/runs/t17/inputs/ids.json" "$O" <<'E'
import json, sys
ids = json.load(open(sys.argv[1]))
for L in (32768, 130944):
    open(sys.argv[2] + "/p%d.ids" % L, "w").write(" ".join(map(str, ids[:L])) + "\n")
E
run() { local arm=$1 L=$2 i=$3 bin=$CAND e=(X=1)
  case $arm in base) bin=$BASE ;; base128) bin=$BASE; e=(ASTRAL_Q8_MMA4_MIN=128) ;; cand0) e=(ASTRAL_Q8_GROUP=0) ;; esac
  [ $L -gt 65536 ] && e+=(ASTRAL_KV8=1)
  local log="$O/t_${L}_${arm}_$i.log"
  env "${e[@]}" timeout 900 "$bin" generate "$A1" 2 "@$O/p$L.ids" > "$log" 2>&1
  echo "$i $arm $L rc=$? $(grep -oE 'prompt [0-9]+ tok in [0-9.]+ s' "$log") tok=$(grep '^tokens:' "$log" | sha256sum | cut -c1-16)"
}
for i in 1 2 3; do order=(base base128 cand cand0); [ $i = 2 ] && order=(cand0 cand base128 base); [ $i = 3 ] && order=(base128 cand0 base cand)
  for L in 32768 130944; do for a in "${order[@]}"; do run $a $L $i; done; done
done | tee "$O/time.txt"
guard || exit 3
K22A_LENGTHS="32768 204800" bash "$TOOLS/k22a_s0.sh" "$CAND" b6d817e > "$O/prof.out" 2>&1
echo "profile rc=$? run $(cat "$LAB/runs/k22/LATEST_S0")" | tee -a "$O/STATUS"
guard > "$O/guard_after.txt" 2>&1 || exit 3
echo DONE >> "$O/STATUS"

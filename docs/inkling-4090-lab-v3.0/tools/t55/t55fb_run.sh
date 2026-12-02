#!/usr/bin/env bash
# T55-FB (t55fb_contract.json): the T55 merge binary on greedy and sampled DFlash2 requests (ASTRAL_SPEC_POLICY=burst vs
# the default; one spec-generate run each with the plain-decoding check and round logs), then one server per arm with
# the session sequence (mode changes inside one process); verdict by t55fb_sum.py. Run only after T55d PASS and after
# selftest, t45_sha and G2 passed on the same binary.
# usage: t55fb_run.sh ASTRAL_EXECUTABLE
set -u
source "$HOME/inkling-lab-v3/env.sh"
TOOLS=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd) || exit 1
AST=${1:?the T55 merge executable}
A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"; DF2="$MODELS/dflash2"; CK="$MODELS/inkling-native"
PY="$LAB/venv/bin/python"; C="$TOOLS/t55fb_contract.json"; T54IN="$LAB/runs/t54/20261202T084843Z-agnCBF/inputs"; PORT=8798
R="$LAB/runs/t55fb"; mkdir -p "$R" || exit 1
O=$(mktemp -d "$R/$(date -u +%Y%m%dT%H%M%SZ)-XXXXXX") || exit 1
echo "$O" > "$R/LATEST" || exit 1
echo "$O"
[ -x "$AST" ] || { echo "missing $AST" >&2; exit 1; }
guard || exit 3
mkdir -p "$O/scripts" "$O/gen" || exit 1
cp "$C" "$TOOLS/t55fb_run.sh" "$TOOLS/t55fb_sum.py" "$TOOLS/../t54/fb_sum.py" "$O/scripts/" || exit 1
sha256sum "$AST" > "$O/executable.sha256" || exit 1
sha256sum "$AST" "$C" "$TOOLS/t55fb_run.sh" "$TOOLS/t55fb_sum.py" "$TOOLS/../t54/fb_sum.py" > "$O/identity.txt" || exit 1
"$PY" -I "$TOOLS/t55fb_sum.py" inputs "$C" "$O" "$LAB/runs/t17/inputs/ids.json" "$T54IN" > "$O/inputs.txt" 2>&1 || { cat "$O/inputs.txt"; exit 1; }
clean() { while IFS= read -r v; do case "$v" in ASTRAL_*) unset "$v";; esac; done < <(compgen -A export); }
plan=$("$PY" -I "$TOOLS/t55fb_sum.py" plan "$C") || exit 1
while read -r name arm input sample kv8 envs; do
  f="$O/gen/${name}_$arm"
  ( clean; export ASTRAL_SPEC_REPS=1 ASTRAL_SPEC_LOG="$f.rounds.jsonl"
    [ "$sample" != - ] && export ASTRAL_SAMPLE="$sample"
    [ "$kv8" = 1 ] && export ASTRAL_KV8=1
    for e in $envs; do export "$e"; done
    "$AST" spec-generate "$A1" "$DF2" 7 512 "@$O/inputs/$input.ids" ) > "$f.txt" 2>&1
  r=$?; echo "$r" > "$f.rc"
  echo "gen ${name}_$arm rc=$r $(grep -oE '= [0-9.]+ tok/s; [0-9]+ rounds' "$f.txt" | head -1) $(grep -oE 'first [0-9]+ / [0-9]+' "$f.txt")" | tee -a "$O/STATUS"
done <<< "$plan"
for arm in burst default; do
  : > "$O/session_$arm.rounds.jsonl"
  ( clean; [ $arm = burst ] && export ASTRAL_SPEC_POLICY=burst
    export ASTRAL_SPEC_LOG="$O/session_$arm.rounds.jsonl"
    exec "$AST" serve "$A1" --checkpoint "$CK" --draft "$DF2" --k 7 --host 127.0.0.1 --port $PORT --ctx 40960 ) > "$O/serve_$arm.log" 2>&1 & SP=$!
  up=0
  for _ in $(seq 900); do
    curl -sf "http://127.0.0.1:$PORT/health" > /dev/null 2>&1 && { up=1; break; }
    kill -0 $SP 2> /dev/null || break
    sleep 1
  done
  if [ $up = 1 ]; then
    "$PY" -I "$TOOLS/t55fb_sum.py" drive "$C" "$O" $arm $PORT > "$O/session_$arm.txt" 2>&1
    echo "session $arm rc=$?" | tee -a "$O/STATUS"
  else
    echo "session $arm server not up" | tee -a "$O/STATUS"
  fi
  kill $SP 2> /dev/null; wait $SP 2> /dev/null; sleep 3
done
guard || exit 3
"$PY" -I "$TOOLS/t55fb_sum.py" sum "$C" "$O" > "$O/summary.txt" 2>&1; r=$?
echo "sum rc=$r" | tee -a "$O/STATUS"
cat "$O/summary.txt"
echo DONE >> "$O/STATUS"
exit $r

#!/usr/bin/env bash
# T53 part 7, the missing cells: API traces of a cold prefill at 130944 (KV8) and 204800, and of a
# prompt with a short tail block (32768 + 1000), each with unprofiled twins. usage: t53_pf.sh BIN
set -u
source "$HOME/inkling-lab-v3/env.sh"
AST=$1; A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"; PY="$LAB/venv/bin/python"
B=$(cat "$LAB/runs/t53/LATEST"); O="$B/pf"; mkdir "$O" || exit 2; rc=0
guard || exit 3
sha256sum "$AST" > "$O/identity.txt"
"$PY" -I -c "import json,sys; print(' '.join(map(str, json.load(open(sys.argv[1]))[:33768])))" "$LAB/runs/t17/inputs/ids.json" > "$O/p33768.ids" || rc=1
for L in 33768 130944 204800; do
  p="$B/p$L.ids"; [ $L = 33768 ] && p="$O/p33768.ids"
  e=(X=1); [ $L = 130944 ] && e=(ASTRAL_KV8=1)
  for r in 1 2 3; do env "${e[@]}" "$AST" generate "$A1" 1 "@$p" > "$O/plain_$L.$r.log" 2>&1 || rc=1; grep -E "^prompt" "$O/plain_$L.$r.log" | sed "s/^/$L unprofiled $r /" | tee -a "$O/pf.txt"; done
  env "${e[@]}" nsys profile --trace=cuda --sample=none --cpuctxsw=none -f true -o "$O/pf_$L" "$AST" generate "$A1" 1 "@$p" > "$O/pf_$L.log" 2>&1 || rc=1
  grep -E "^prompt" "$O/pf_$L.log" | sed "s/^/$L nsys /" | tee -a "$O/pf.txt"
  nsys export --type sqlite -o "$O/pf_$L.sqlite" -f true "$O/pf_$L.nsys-rep" > /dev/null 2>&1 || rc=1
  "$PY" -I "$LAB/pkg/tools/t53/t53_api.py" prefill "$O/pf_$L.sqlite" | sed "s/^/$L /" | tee -a "$O/pf.txt"
done
guard || exit 3
[ "$(grep -c unprofiled "$O/pf.txt")" = 9 ] || rc=1
echo "PF rc=$rc"; exit $rc

#!/usr/bin/env bash
# T41 addendum: does each negative control of t25_e.sh change the serving path at all? (After T45
# the old dp4a control, ASTRAL_DECODE_DP4A=1 alone, gave logits bit-identical to the default.)
# On the first N tokens of one set-E document: llama.cpp -ub 1 dense logits (the base whose ids
# the dump reads), the Astral serving path (dump-logits: prefill FIRST tokens, then decode) with the
# default environment and with each NEGS environment; bin SHA256 and t25_kld.py (default vs each
# control, llama ub1 vs each). A control whose bin equals the default's perturbs nothing: exit 1.
# usage: t25_negcheck.sh [doc index, default 0] [N tokens, default 2048]   (env: NEGS as t25_e.sh, extra env in BASE_ENV)
set -u
source "$HOME/inkling-lab-v3/env.sh"
A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"
AST="$LAB/src/astral/target/release/astral"; PY="$LAB/venv/bin/python"; T="$LAB/pkg/tools/t25"; DENSE="$LAB/runs/t25_dense"
DOC=${1:-0}; N=${2:-2048}; FIRST=512
NEGS=${NEGS:-dp4a:ASTRAL_DECODE_LEGACY=1,ASTRAL_DECODE_DP4A=1 r2:ASTRAL_PASSES=2}
IFS=, read -ra BE <<< "${BASE_ENV:-X_NEGCHECK=1}"
O="$LAB/runs/t25/$(date -u +%Y%m%dT%H%M%SZ)-negcheck"; mkdir -p "$O"; echo "$O" > "$LAB/runs/t25/LATEST_negcheck"
guard || exit 3
{ sha256sum "$AST" "$DENSE" "$LAB/runs/t25/inputs-e/ids_e.json"; echo "doc $DOC n $N first $FIRST negs $NEGS base_env ${BE[*]}"; } > "$O/identity.txt"
"$PY" -I -c "import json,sys; print(' '.join(map(str, json.load(open(sys.argv[1]))[int(sys.argv[2])]['ids'][:int(sys.argv[3])])))" "$LAB/runs/t25/inputs-e/ids_e.json" $DOC $N > "$O/ids.txt"
rc=0
"$DENSE" "$A1" "$O/ids.txt" $FIRST 1 "$O/ll1.bin" > "$O/ll1.log" 2>&1 || rc=2
env "${BE[@]}" ASTRAL_DUMP_FIRST=$FIRST ASTRAL_DUMP_PREFILL=1 "$AST" dump-logits "$A1" "$O/ll1.bin" "$O/def.bin" > "$O/def.log" 2>&1 || rc=2
P=("bin:$O/ll1.bin=bin:$O/def.bin")
for ng in $NEGS; do
  IFS=, read -ra nev <<< "${ng#*:}"
  env "${BE[@]}" "${nev[@]}" ASTRAL_DUMP_FIRST=$FIRST ASTRAL_DUMP_PREFILL=1 "$AST" dump-logits "$A1" "$O/ll1.bin" "$O/neg_${ng%%:*}.bin" > "$O/neg_${ng%%:*}.log" 2>&1 || rc=2
  P+=("bin:$O/ll1.bin=bin:$O/neg_${ng%%:*}.bin" "bin:$O/def.bin=bin:$O/neg_${ng%%:*}.bin")
done
( cd "$O" && sha256sum *.bin > bins.sha256 )
"$PY" -I "$T/t25_kld.py" "$O/kld.json" "${P[@]}" > "$O/kld.txt" 2>&1 || rc=2
d=$(awk '$2 == "def.bin" {print $1}' "$O/bins.sha256")
for ng in $NEGS; do   # no pipe here: rc must survive the loop
  n=$(awk -v f="neg_${ng%%:*}.bin" '$2 == f {print $1}' "$O/bins.sha256")
  if [ "$n" = "$d" ]; then echo "${ng%%:*}: IDENTICAL to default (perturbs nothing)"; [ $rc = 0 ] && rc=1; else echo "${ng%%:*}: differs from default"; fi >> "$O/summary.txt"
done
cat "$O/summary.txt"
rm -f "$O"/*.bin
guard || exit 3
echo "rc=$rc" | tee -a "$O/summary.txt"
exit $rc

#!/usr/bin/env bash
# K18: where a speculative round's time goes at long context. nsys CUDA trace (graph nodes) of
# spec-generate DFlash2 k = 7 (DSpark k = 6 with "dsp"), N tokens (default 64), after the first
# L (default 204800) tokens of the T17 corpus; k18_specprof.py splits the split-attention time by
# gridZ (verify rows vs plain decode). spec-generate's own log gives rounds and decode wall time.
# usage: [SPEC_K=k] k18_specprof.sh [df2|dsp] [L] [N] [binary]
set -u
source "$HOME/inkling-lab-v3/env.sh"
A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"; PY="$LAB/venv/bin/python"
D=${1:-df2}; L=${2:-204800}; N=${3:-64}; AST=${4:-$LAB/src/astral/target/release/astral}
dr="$MODELS/dflash2"; k=7; [ "$D" = dsp ] && { dr="$MODELS/inkling-native"; k=6; }
[ -n "${SPEC_K:-}" ] && k=$SPEC_K   # with ASTRAL_SPEC_FIXED=1 (DSpark) every pass has k + 1 rows
O="$LAB/runs/k18/$(date -u +%Y%m%dT%H%M%SZ)-specprof"; mkdir -p "$O"; echo "$O" > "$LAB/runs/k18/LATEST_SPECPROF"
guard || exit 3
sha256sum "$AST" > "$O/identity.txt"; echo "draft $D k $k L $L N $N ASTRAL_ATTN_ROWS=${ASTRAL_ATTN_ROWS:-} ASTRAL_SPEC_FIXED=${ASTRAL_SPEC_FIXED:-}" >> "$O/identity.txt"
"$PY" -I -c "import json,sys; print(' '.join(map(str, json.load(open(sys.argv[1]))[:int(sys.argv[2])])))" "$LAB/runs/t17/inputs/ids.json" "$L" > "$O/p.ids"
nsys profile --trace=cuda --cuda-graph-trace=node --sample=none --cpuctxsw=none -f true -o "$O/spec" "$AST" spec-generate "$A1" "$dr" $k $N "@$O/p.ids" > "$O/spec.log" 2>&1; rc=$?
nsys export --type sqlite -o "$O/spec.sqlite" -f true "$O/spec.nsys-rep" > /dev/null 2>&1
"$PY" -I "$LAB/pkg/tools/k18/k18_specprof.py" "$O/spec.sqlite" > "$O/attn.txt" 2>&1 || rc=1
rm -f "$O/spec.sqlite" "$O/p.ids"
{ grep -E "^run|plain decode|equals" "$O/spec.log"; cat "$O/attn.txt"; } | tee "$O/summary.txt"
guard || exit 3
exit $rc

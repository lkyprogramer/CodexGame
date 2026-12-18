#!/usr/bin/env bash
# K20 (three query heads per block for the one-row split attention; ASTRAL_ATTN_HEADS3=1, default off) on the prototype
# build $LAB/scratch/k20. Gates (written before any run):
#  path   a HEADS3 run must print "K20 heads3 path taken" and an unset run must not (else the identity check is vacuous)
#  res    registers / spill of astral_ink_attn_splith3*
#  ident  same binary, HEADS3 unset vs 1: dump-final-logits (T20 B + D) byte-identical in f16 and ASTRAL_KV8=1; t45-diff rc 0
#         (row 0 of a verify pass vs a decode step) with HEADS3=1 in f16 and KV8
#  speed  generate 256 tokens, 3 alternations HEADS3 unset vs 1: 1024 f16 (control), 65536 f16, 130944 KV8, 200704 KV8.
#         Keep only if at 130944 or 200704 KV8 the median step time drops >= 1% and by more than the spread (max - min) of the
#         same arm, and no length gets slower by more than its spread; otherwise NO_BENEFIT.
# usage: k20.sh [stages, default "res ident speed"]
set -u
source "$HOME/inkling-lab-v3/env.sh"
ST=${1:-res ident speed}; has() { [[ " $ST " == *" $1 "* ]]; }
AST="$LAB/scratch/k20/target/release/astral"; A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"; PY="$LAB/venv/bin/python"
T20=$(cat "$LAB/runs/t20/LATEST"); O="$LAB/runs/k20/$(date -u +%Y%m%dT%H%M%SZ)"; mkdir -p "$O"; echo "$O" > "$LAB/runs/k20/LATEST"
ids() { "$PY" -I -c "import json,sys; print(' '.join(map(str, json.load(open(sys.argv[1]))[int(sys.argv[3]):int(sys.argv[3])+int(sys.argv[2])])))" "$LAB/runs/t17/inputs/ids.json" "$1" "$2"; }
rc=0; guard || exit 3
{ sha256sum "$AST" "$A1"; date -u +%FT%TZ; } > "$O/identity.txt"
if has res; then
  F=$(find "$LAB/scratch/k20/target/release/build" -name "inkling*.fatbin" | head -1)
  "$LAB/toolchains/cuda-12.8/bin/cuobjdump" -res-usage "$F" 2>&1 | grep -A1 "Function astral_ink_attn_split" | grep -v "^--" | paste - - | grep -oE "astral_ink_attn_split[a-z0-9_]*|REG:[0-9]+|STACK:[0-9]+|LOCAL:[0-9]+" | paste - - - - | tee "$O/res.txt"
fi
if has ident; then
  for mode in f16 kv8; do
    e=(X=1); [ $mode = kv8 ] && e=(ASTRAL_KV8=1)
    for m in off on; do
      h=(X=1); [ $m = on ] && h=(ASTRAL_ATTN_HEADS3=1)
      mkdir -p "$O/as_${mode}_$m"
      env "${e[@]}" "${h[@]}" "$AST" dump-final-logits "$A1" "$T20/manifest_bd.tsv" "$O/as_${mode}_$m" > "$O/as_${mode}_$m.log" 2>&1 || { echo "$mode $m dump rc=$?"; rc=1; }
    done
    n=0; bad=0
    for f in "$O/as_${mode}_off"/*.f32; do n=$((n + 1)); cmp -s "$f" "$O/as_${mode}_on/$(basename "$f")" || bad=$((bad + 1)); done
    on=$(grep -c "K20 heads3 path" "$O/as_${mode}_on.log"); off=$(grep -c "K20 heads3 path" "$O/as_${mode}_off.log")
    echo "ident $mode: $n files, $bad differ; path marker on=$on off=$off"
    { [ $n -gt 0 ] && [ $bad = 0 ] && [ $on -ge 1 ] && [ $off = 0 ]; } || rc=1
  done > "$O/ident.txt" 2>&1; cat "$O/ident.txt"
  ids 30008 0 > "$O/p30008.ids"
  for mode in f16 kv8; do
    e=(X=1); [ $mode = kv8 ] && e=(ASTRAL_KV8=1)
    env "${e[@]}" ASTRAL_ATTN_HEADS3=1 "$AST" t45-diff "$A1" 30000 7 "@$O/p30008.ids" > "$O/t45_$mode.txt" 2>&1; r=$?
    echo "t45-diff $mode HEADS3=1 rc=$r $(tail -1 "$O/t45_$mode.txt" | cut -c1-120)"; [ $r = 0 ] || rc=1
  done | tee -a "$O/ident.txt"
  grep -q "rc=[1-9]" "$O/ident.txt" && rc=1
  grep -q "[1-9][0-9]* differ" "$O/ident.txt" && rc=1
  rm -rf "$O"/as_*_on "$O"/as_*_off
fi
guard || exit 3
if has speed; then
  ids 1024 200000 > "$O/p1024.ids"; ids 65536 0 > "$O/p65536.ids"; ids 130944 0 > "$O/p130944.ids"; ids 200704 0 > "$O/p200704.ids"
  for i in 1 2 3; do for m in off on; do
    h=(X=1); [ $m = on ] && h=(ASTRAL_ATTN_HEADS3=1)
    for spec in "1024 f16" "65536 f16" "130944 kv8" "200704 kv8"; do
      set -- $spec; e=(X=1); [ $2 = kv8 ] && e=(ASTRAL_KV8=1)
      echo "$i $m $1 $2 $(env "${e[@]}" "${h[@]}" timeout 400 "$AST" generate "$A1" 256 "@$O/p$1.ids" 2>&1 | grep -oE "decode [0-9]+ tok at [0-9.]+ tok/s")"
    done
  done; done | tee "$O/speed.txt"
fi
guard || rc=3
echo "rc=$rc"; echo K20_DONE; exit $rc

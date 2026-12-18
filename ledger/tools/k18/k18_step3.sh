#!/usr/bin/env bash
# K18 step 3: the multi-row split with the scores reduced by a transposed xor-butterfly (N - 1
# shuffles for N (row, key) scores instead of 5 N) and each probability computed by one lane
# (k18_step3.patch, kernels astral_ink_attn_splitt*, selected with ASTRAL_K18=tr on top of
# ASTRAL_ATTN_ROWS = 4 / 8). Builds the patch in $LAB/src/astral-k18, then:
#  res    registers / local memory of the split kernels;
#  ident  dump-verify-logits (T20 set-B manifest, DSpark k = 6 and 7, f16 and ASTRAL_KV8=1):
#         ASTRAL_K18=tr with 4 and 8 rows vs 1 row, cmp of every file; t45-diff p = 30000, k = 7;
#  prof   k18_specprof.sh dsp 204800 at fixed k = 7 (8 rows per pass), ASTRAL_K18=tr, 4 and 8 rows;
#  speed  spec-generate DFlash2 k = 7, 64 tokens after 204800 / 32768 tokens: rows 4 (step 2), tr 4, tr 8.
# usage: k18_step3.sh [stages, default "build res ident prof speed"]
set -u
source "$HOME/inkling-lab-v3/env.sh"
ST=${1:-build res ident prof speed}
S="$LAB/src/astral-k18"; A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"; PY="$LAB/venv/bin/python"
NATIVE="$MODELS/inkling-native"; DF2="$MODELS/dflash2"; T20=$(cat "$LAB/runs/t20/LATEST"); AST="$S/target/release/astral"
O="$LAB/runs/k18/$(date -u +%Y%m%dT%H%M%SZ)-step3"; mkdir -p "$O"; echo "$O" > "$LAB/runs/k18/LATEST_STEP3"
has() { [[ " $ST " == *" $1 "* ]]; }
ids() { "$PY" -I -c "import json,sys; print(' '.join(map(str, json.load(open(sys.argv[1]))[int(sys.argv[3]):int(sys.argv[3])+int(sys.argv[2])])))" "$LAB/runs/t17/inputs/ids.json" "$1" "$2"; }
rc=0
guard || exit 3
if has build; then
  rm -rf "$S/crates"; mkdir -p "$S"
  tar -C "$LAB/src/astral" --exclude='./target*' --exclude=./.git -cf - . | tar -C "$S" -xf -
  ( cd "$S" && patch -p1 < "$LAB/pkg/tools/k18/k18_step3.patch" ) || exit 1
  ( cd "$S" && export CARGO_TARGET_DIR="$S/target" ASTRAL_CUDA_ARCHS=89 NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc" CUDA_PATH="$LAB/toolchains/cuda-12.8" PATH="$LAB/toolchains/cuda-12.8/bin:$PATH" && nice -n 10 cargo build --release 2>&1 | grep -E "^error|^warning: unused|Finished" | head -20 )
  guard || exit 3
fi
[ -x "$AST" ] || exit 1
sha256sum "$AST" | tee "$O/identity.txt"
if has res; then
  F=$(find "$S/target/release/build" -name "inkling.fatbin" | head -1)
  "$LAB/toolchains/cuda-12.8/bin/cuobjdump" -res-usage "$F" 2>&1 | grep -A1 "Function astral_ink_attn_split" | grep -v "^--" | paste - - | grep -oE "astral_ink_attn_split[a-z0-9_]*|REG:[0-9]+|STACK:[0-9]+|LOCAL:[0-9]+" | paste - - - - | tee "$O/res.txt"
fi
if has ident; then
  echo "== ident"
  for mode in f16 kv8; do
    e=(X=1); [ $mode = kv8 ] && e=(ASTRAL_KV8=1)
    for K in 6 7; do
      for m in 1 4 8; do
        d="$O/vf_${mode}_k${K}_m$m"; mkdir -p "$d"
        env "${e[@]}" ASTRAL_K18=tr ASTRAL_ATTN_ROWS=$m ASTRAL_SPEC_FIXED=1 "$AST" dump-verify-logits "$A1" "$NATIVE" $K "$T20/manifest_b.tsv" "$d" > "$d.log" 2>&1 || echo "dump $mode k$K rows $m FAILED rc=$?"
      done
      for m in 4 8; do
        n=0; bad=0
        for f in "$O/vf_${mode}_k${K}_m1"/*.f32; do
          n=$((n + 1)); cmp -s "$f" "$O/vf_${mode}_k${K}_m$m/$(basename "$f")" || bad=$((bad + 1))
        done
        echo "verify logits $mode k$K tr rows $m vs 1 row: $n files, $bad differ"
      done
    done
  done | tee "$O/ident.txt"
  ids 30008 0 > "$O/p30008.ids"
  for mode in f16 kv8; do
    e=(X=1); [ $mode = kv8 ] && e=(ASTRAL_KV8=1)
    for m in 4 8; do
      env "${e[@]}" ASTRAL_K18=tr ASTRAL_ATTN_ROWS=$m "$AST" t45-diff "$A1" 30000 7 "@$O/p30008.ids" > "$O/t45diff_${mode}_m$m.txt" 2>&1
      echo "t45-diff $mode tr rows $m rc=$? $(tail -1 "$O/t45diff_${mode}_m$m.txt")"
    done
  done | tee -a "$O/ident.txt"
  grep -qE "FAILED| [1-9][0-9]* differ| 0 files" "$O/ident.txt" && rc=1
  [ "$(grep -c "row 0 identical in all" "$O/ident.txt")" = 4 ] || rc=1
  rm -rf "$O"/vf_*/ "$O/p30008.ids"
  guard || exit 3
fi
if has prof; then
  for m in 4 8; do
    echo "== prof dsp fixed k 7 tr rows $m"
    SPEC_K=7 ASTRAL_SPEC_FIXED=1 ASTRAL_K18=tr ASTRAL_ATTN_ROWS=$m bash "$LAB/pkg/tools/k18/k18_specprof.sh" dsp 204800 64 "$AST" > "$O/prof_tr$m.out" 2>&1 || rc=1
    grep -E "^run|equals|gridZ|attn_split|all kernels" "$O/prof_tr$m.out" | tee -a "$O/prof.txt"
  done
fi
if has speed; then
  echo "== speed"
  for L in 204800 32768; do
    ids $L 0 > "$O/p$L.ids"
    for v in m4 tr4 tr8; do
      e=(ASTRAL_ATTN_ROWS=${v#*[mr]}); [ "${v%[48]}" = tr ] && e+=(ASTRAL_K18=tr)
      env "${e[@]}" "$AST" spec-generate "$A1" "$DF2" 7 64 "@$O/p$L.ids" > "$O/spec_${L}_$v.log" 2>&1
      echo "$L df2 $v | $(grep -E "^run" "$O/spec_${L}_$v.log" | grep -oE "decode [0-9]+ tok in [0-9.]+ s = [0-9.]+ tok/s; [0-9]+ rounds" | paste -sd "|") | $(grep -o "equals plain greedy for the first [0-9]* / [0-9]*" "$O/spec_${L}_$v.log")"
    done
    rm -f "$O/p$L.ids"
  done | tee "$O/speed.txt"
  [ "$(grep -c "equals plain greedy for the first 64 / 64" "$O/speed.txt")" = 6 ] || rc=1
fi
guard || exit 3
echo "rc=$rc" | tee "$O/STATUS"
echo STEP3_DONE
exit $rc

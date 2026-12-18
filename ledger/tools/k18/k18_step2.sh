#!/usr/bin/env bash
# K18 step 2: multi-row split attention for verify passes (MROW = 4 or 8: one block takes R rows
# of one head on a global slot, so every key is loaded once for all of them; MROW = 1: one row per
# block). The fork reads it as ASTRAL_ATTN_ROWS (default 4); results/step2.txt was measured before
# that commit, with the same kernels under ASTRAL_K18_MROW = 0 / 4 / 8 (0 = one row, then the
# default). Builds $LAB/src/astral, then:
#  res    register / spill use of the astral_ink_attn_splitm* kernels;
#  ident  bit identity: dump-verify-logits on T20's set-B manifest, DSpark k = 6 and 7 (7 and 8
#         rows), f16 and ASTRAL_KV8=1, MROW 1 / 4 / 8, cmp of every logits file; t45-diff at
#         p = 30000, k = 7 (row 0 of an 8-row pass vs a decode step, every slot), f16 and KV8;
#  speed  spec-generate DFlash2 k = 7, 64 tokens after L tokens of the T17 corpus, MROW 1 / 4 / 8,
#         L = 1000 / 32768 / 130944 (f16) / 204800 (KV8); DSpark k = 6 at 204800;
#  sha    t45_sha.sh (spec == plain, one token SHA per prompt) with MROW = 8 and 4;
#  prof   k18_specprof.sh df2 204800 with MROW = PROF_ROWS (default 4).
# usage: k18_step2.sh [stages, default "build res ident speed sha prof"]
set -u
source "$HOME/inkling-lab-v3/env.sh"
ST=${1:-build res ident speed sha prof}; PROF_ROWS=${PROF_ROWS:-4}
A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"; AST="$LAB/src/astral/target/release/astral"; PY="$LAB/venv/bin/python"
NATIVE="$MODELS/inkling-native"; DF2="$MODELS/dflash2"; T20=$(cat "$LAB/runs/t20/LATEST")
O="$LAB/runs/k18/$(date -u +%Y%m%dT%H%M%SZ)-step2"; mkdir -p "$O"; echo "$O" > "$LAB/runs/k18/LATEST_STEP2"
has() { [[ " $ST " == *" $1 "* ]]; }
ids() { "$PY" -I -c "import json,sys; print(' '.join(map(str, json.load(open(sys.argv[1]))[int(sys.argv[3]):int(sys.argv[3])+int(sys.argv[2])])))" "$LAB/runs/t17/inputs/ids.json" "$1" "$2"; }
rc=0
guard || exit 3
if has build; then
  cd "$LAB/src/astral" && export ASTRAL_CUDA_ARCHS=89 NVCC=$LAB/toolchains/cuda-12.8/bin/nvcc CUDA_PATH=$LAB/toolchains/cuda-12.8 PATH=$LAB/toolchains/cuda-12.8/bin:$PATH
  nice -n 10 cargo build --release 2>&1 | grep -E "^error|^warning: unused|Finished" | tee "$O/build.txt"
  cd - > /dev/null
  guard || exit 3
fi
{ git -C "$LAB/src/astral" rev-parse HEAD; git -C "$LAB/src/astral" status --short; sha256sum "$AST"; } > "$O/identity.txt"
cat "$O/identity.txt"
if has res; then
  echo "== res"
  F=$(find "$LAB/src/astral/target/release/build" -name "inkling*.fatbin" -newer "$LAB/src/astral/crates/kernels-src/cu/inkling.cu" | head -1)
  echo "fatbin $F"
  "$LAB/toolchains/cuda-12.8/bin/cuobjdump" -res-usage "$F" 2>&1 | grep -A1 "Function astral_ink_attn_split" | grep -v "^--" | paste - - | grep -oE "astral_ink_attn_split[a-z0-9_]*|REG:[0-9]+|STACK:[0-9]+|LOCAL:[0-9]+" | paste - - - - | tee "$O/res.txt"
fi
if has ident; then
  echo "== ident"
  for mode in f16 kv8; do
    e=(X=1); [ $mode = kv8 ] && e=(ASTRAL_KV8=1)
    for K in 6 7; do
      for m in 1 4 8; do
        d="$O/vf_${mode}_k${K}_m$m"; mkdir -p "$d"
        env "${e[@]}" ASTRAL_ATTN_ROWS=$m ASTRAL_SPEC_FIXED=1 "$AST" dump-verify-logits "$A1" "$NATIVE" $K "$T20/manifest_b.tsv" "$d" > "$d.log" 2>&1 || echo "dump $mode k$K MROW $m FAILED rc=$?"
      done
      for m in 4 8; do
        n=0; bad=0
        for f in "$O/vf_${mode}_k${K}_m1"/*.f32; do
          n=$((n + 1)); cmp -s "$f" "$O/vf_${mode}_k${K}_m$m/$(basename "$f")" || bad=$((bad + 1))
        done
        echo "verify logits $mode k$K MROW $m vs 1 row: $n files, $bad differ"
      done
    done
  done | tee "$O/ident.txt"
  ids 30008 0 > "$O/p30008.ids"
  for mode in f16 kv8; do
    e=(X=1); [ $mode = kv8 ] && e=(ASTRAL_KV8=1)
    for m in 1 4 8; do
      env "${e[@]}" ASTRAL_ATTN_ROWS=$m "$AST" t45-diff "$A1" 30000 7 "@$O/p30008.ids" > "$O/t45diff_${mode}_m$m.txt" 2>&1
      echo "t45-diff $mode MROW $m rc=$? $(tail -1 "$O/t45diff_${mode}_m$m.txt")"
    done
  done | tee -a "$O/ident.txt"
  # (the loops run in pipe subshells: judge from the file)
  grep -qE "FAILED| [1-9][0-9]* differ| 0 files" "$O/ident.txt" && rc=1
  [ "$(grep -c "row 0 identical in all" "$O/ident.txt")" = 6 ] || rc=1
  rm -rf "$O"/vf_*/ "$O/p30008.ids"
  guard || exit 3
fi
if has speed; then
  echo "== speed"
  for L in 1000 32768 130944 204800; do
    off=$([ $L -le 1000 ] && echo 200000 || echo 0)
    ids $L $off > "$O/p$L.ids"
    cs="df2"; [ $L = 204800 ] && cs="df2 dsp"
    for c in $cs; do
      d=$DF2; k=7; [ $c = dsp ] && { d=$NATIVE; k=6; }
      for m in 1 4 8; do
        ASTRAL_ATTN_ROWS=$m "$AST" spec-generate "$A1" "$d" $k 64 "@$O/p$L.ids" > "$O/spec_${L}_${c}_m$m.log" 2>&1
        echo "$L $c MROW $m | $(grep -E "^run" "$O/spec_${L}_${c}_m$m.log" | grep -oE "decode [0-9]+ tok in [0-9.]+ s = [0-9.]+ tok/s; [0-9]+ rounds" | paste -sd "|") | $(grep -o "plain decode [0-9]* tok at [0-9.]* tok/s" "$O/spec_${L}_${c}_m$m.log") | $(grep -o "equals plain greedy for the first [0-9]* / [0-9]*" "$O/spec_${L}_${c}_m$m.log")"
      done
    done
    rm -f "$O/p$L.ids"
  done | tee "$O/speed.txt"
  [ "$(grep -c "equals plain greedy for the first 64 / 64" "$O/speed.txt")" = 15 ] || rc=1
  guard || exit 3
fi
if has sha; then
  for m in 8 4; do
    echo "== sha MROW $m"; ASTRAL_ATTN_ROWS=$m bash "$LAB/pkg/tools/t45/t45_sha.sh" > "$O/sha_m$m.out" 2>&1 || rc=1; tail -4 "$O/sha_m$m.out" | tee -a "$O/sha.txt"
    echo "dir $(cat "$LAB/runs/t45/LATEST")" | tee -a "$O/sha.txt"
  done
fi
if has prof; then
  echo "== prof MROW $PROF_ROWS"; ASTRAL_ATTN_ROWS=$PROF_ROWS bash "$LAB/pkg/tools/k18/k18_specprof.sh" df2 204800 64 2>&1 | grep -E "^run|equals|gridZ|attn_split" | tee "$O/prof_m$PROF_ROWS.txt"
fi
guard || exit 3
echo "rc=$rc" | tee "$O/STATUS"
echo STEP2_DONE
exit $rc

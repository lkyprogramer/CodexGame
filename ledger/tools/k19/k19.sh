#!/usr/bin/env bash
# K19 (expert weights read with L1::no_allocate in gemm_items<NVFP4>: decode / verify) and DM-02
# (gemm_mma3 stages only the activation tiles it multiplies: prefill), one build in
# $LAB/src/astral-k19 against the current default binary. The two touch different kernels, so
# decode / spec times belong to K19 and prefill times to DM-02.
#  ident  dump-final-logits (T20 B + D, step / prefill / decode) and dump-verify-logits k = 7, cmp;
#         t45-diff at p = 2000 (exit code now fail-closed)
#  speed  3 alternations: plain decode 1K (256 tokens), DSpark k 7 spec 512 tokens (p00), prefill
#         2048 / 512 / 100 tokens
# Both binaries are run from the same place in the loop, base first.
# usage: k19.sh [stages, default "build ident speed"]
set -u
source "$HOME/inkling-lab-v3/env.sh"
ST=${1:-build ident speed}; has() { [[ " $ST " == *" $1 "* ]]; }
S="$LAB/src/astral-k19"; BASE="$LAB/src/astral/target/release/astral"; CAND="$S/target/release/astral"
A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"; NATIVE="$MODELS/inkling-native"; PY="$LAB/venv/bin/python"
T20=$(cat "$LAB/runs/t20/LATEST"); W=$(cat "$LAB/runs/w2/LATEST")/t13
O="$LAB/runs/k19/$(date -u +%Y%m%dT%H%M%SZ)"; mkdir -p "$O"; echo "$O" > "$LAB/runs/k19/LATEST"
ids() { "$PY" -I -c "import json,sys; print(' '.join(map(str, json.load(open(sys.argv[1]))[int(sys.argv[3]):int(sys.argv[3])+int(sys.argv[2])])))" "$LAB/runs/t17/inputs/ids.json" "$1" "$2"; }
rc=0; guard || exit 3
if has build; then
  rm -rf "$S/crates"; mkdir -p "$S"
  tar -C "$LAB/src/astral" --exclude='./target*' --exclude=./.git -cf - . | tar -C "$S" -xf -
  ( cd "$S" && patch -p1 < "$LAB/pkg/tools/k19/k19.patch" ) || exit 1
  ( cd "$S" && export CARGO_TARGET_DIR="$S/target" ASTRAL_CUDA_ARCHS=89 NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc" CUDA_PATH="$LAB/toolchains/cuda-12.8" PATH="$LAB/toolchains/cuda-12.8/bin:$PATH" && nice -n 10 cargo build --release 2>&1 | grep -E "^error|^warning: unused|Finished" | head -20 ) || exit 1
  guard || exit 3
fi
sha256sum "$BASE" "$CAND" | tee "$O/identity.txt" || exit 1
if has ident; then
  for b in base cand; do
    X=$BASE; [ $b = cand ] && X=$CAND
    mkdir -p "$O/$b/as" "$O/$b/vf"
    "$X" dump-final-logits "$A1" "$T20/manifest_bd.tsv" "$O/$b/as" > "$O/$b/as.log" 2>&1 || { echo "$b dump-final rc=$?"; rc=1; }
    ASTRAL_SPEC_FIXED=1 "$X" dump-verify-logits "$A1" "$NATIVE" 7 "$T20/manifest_b.tsv" "$O/$b/vf" > "$O/$b/vf.log" 2>&1 || { echo "$b dump-verify rc=$?"; rc=1; }
  done
  for d in as vf; do
    n=0; bad=0
    for f in "$O/base/$d"/*.f32; do n=$((n + 1)); cmp -s "$f" "$O/cand/$d/$(basename "$f")" || bad=$((bad + 1)); done
    echo "ident $d: $n files, $bad differ"; [ $n -gt 0 ] && [ $bad = 0 ] || rc=1
  done
  ids 2008 0 > "$O/p.ids"; "$CAND" t45-diff "$A1" 2000 7 "@$O/p.ids" > "$O/t45diff.txt" 2>&1; r=$?
  echo "t45-diff rc=$r $(tail -1 "$O/t45diff.txt")"; [ $r = 0 ] || rc=1
  rm -rf "$O/base" "$O/cand"; guard || exit 3
fi
if has speed; then
  for i in 1 2 3; do for b in base cand; do
    X=$BASE; [ $b = cand ] && X=$CAND
    echo "$i $b decode1k $("$X" generate "$A1" 256 $(ids 1000 200000) 2>&1 | grep -oE "decode [0-9]+ tok at [0-9.]+ tok/s")"
    ASTRAL_SPEC_NO_CHECK=1 "$X" spec-generate "$A1" "$NATIVE" 7 512 "@$W/p00.ids" > "$O/spec.log" 2>&1
    echo "$i $b spec $(grep -oE "decode [0-9]+ tok in [0-9.]+ s = [0-9.]+ tok/s; [0-9]+ rounds" "$O/spec.log" | paste -sd "|") sha $(grep -o "spec tokens: .*" "$O/spec.log" | sha256sum | cut -c1-12)"
    for n in 2048 512 100; do echo "$i $b prefill $n $("$X" generate "$A1" 1 $(ids $n 200000) 2>&1 | grep -oE "prompt [0-9]+ tok in [0-9.]+ s")"; done
  done; done | tee "$O/speed.txt"
  guard || exit 3
fi
echo "rc=$rc"; echo K19_DONE; exit $rc

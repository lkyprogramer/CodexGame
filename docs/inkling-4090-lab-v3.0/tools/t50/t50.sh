#!/usr/bin/env bash
# T50 sampling: build $LAB/src/astral, API unit tests, selftest (chi-square + controls), t45_sha.sh
# (T = 0 unchanged: p00 SHA 076da14dfe9309d4), then for 2 prompts and 2 settings: spec-generate with
# DSpark k = 1 / 3 / 6 fixed, adaptive and DFlash2 under one seed must give one token SHA and equal
# plain sampling; another seed must give another SHA. Cost: plain 1K decode at T = 0 / 1 / top_p 0.9.
# usage: t50.sh
set -u
source "$HOME/inkling-lab-v3/env.sh"
A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"; AST="$LAB/src/astral/target/release/astral"; PY="$LAB/venv/bin/python"
O="$LAB/runs/t50/$(date -u +%Y%m%dT%H%M%SZ)"; mkdir -p "$O"; echo "$O" > "$LAB/runs/t50/LATEST"; rc=0
W=$(cat "$LAB/runs/w2/LATEST")/t13
guard || exit 3
( cd "$LAB/src/astral" && export ASTRAL_CUDA_ARCHS=89 NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc" CUDA_PATH="$LAB/toolchains/cuda-12.8" PATH="$LAB/toolchains/cuda-12.8/bin:$PATH" && set -o pipefail && nice -n 10 cargo build --release 2>&1 | grep -E "^(error|warning: unused)|-->|Finished" && nice -n 10 cargo test --release -p astral-api 2>&1 | grep -E "^test result|FAILED|panicked|^error" | head -5 ) || exit 1
guard || exit 3; sha256sum "$AST"
"$AST" selftest > "$O/selftest.txt" 2>&1; r=$?; echo "selftest rc=$r"; grep -E "ink_sample|chi2" "$O/selftest.txt" | head -12; [ $r = 0 ] || rc=1
bash "$LAB/pkg/tools/t45/t45_sha.sh" > "$O/sha.out" 2>&1 || rc=1; tail -4 "$O/sha.out"
for p in p00 p05; do for sp in 0.7,1.0 1.0,0.9; do
  for c in k1 k3 k6 burst df2 seed2; do
    e=(X=1); d="$MODELS/inkling-native"; k=6; seed=42
    case $c in k*) e=(ASTRAL_SPEC_FIXED=1); k=${c#k};; df2) d="$MODELS/dflash2"; k=7;; seed2) seed=43;; esac
    env "${e[@]}" ASTRAL_SAMPLE=$sp,$seed ASTRAL_SPEC_REPS=1 "$AST" spec-generate "$A1" "$d" $k 256 "@$W/$p.ids" > "$O/$p.$sp.$c.txt" 2>&1 || { echo "$p $sp $c rc=$?"; rc=1; }
    grep -q "equals plain greedy for the first 256 / 256" "$O/$p.$sp.$c.txt" || { echo "$p $sp $c: spec differs from plain: $(grep -o "equals plain.*" "$O/$p.$sp.$c.txt")"; rc=1; }
    grep -o "spec tokens: \[[^]]*\]" "$O/$p.$sp.$c.txt" | sha256sum | cut -c1-16 > "$O/$p.$sp.$c.sha"
  done
  n=$(cat "$O/$p.$sp".{k1,k3,k6,burst,df2}.sha | sort -u | wc -l); s2=$(cat "$O/$p.$sp.seed2.sha"); s1=$(cat "$O/$p.$sp.k1.sha")
  echo "$p T,top_p $sp: $n distinct SHA over 5 configs ($s1), other seed $s2; $(grep -oE "acceptance [0-9.]+%" "$O/$p.$sp.burst.txt")"
  [ $n = 1 ] && [ "$s1" != "$s2" ] || rc=1
done; done
I=$("$PY" -I -c "import json,sys; print(' '.join(map(str, json.load(open(sys.argv[1]))[200000:201000])))" "$LAB/runs/t17/inputs/ids.json")
for i in 1 2 3; do for s in 0,1.0,1 1.0,1.0,1 1.0,0.9,1; do echo "cost $i $s $(ASTRAL_SAMPLE=$s "$AST" generate "$A1" 256 $I 2>&1 | grep -oE "decode [0-9]+ tok at [0-9.]+ tok/s")"; done; done
guard || exit 3
echo "rc=$rc"; echo T50_DONE; exit $rc

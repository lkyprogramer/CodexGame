#!/usr/bin/env bash
# T50 sampling: build $LAB/src/astral, API unit tests, selftest (chi-square + controls), t45_sha.sh
# (T = 0 unchanged: p00 SHA 076da14dfe9309d4), then for 2 prompts and 2 settings: spec-generate with
# DSpark k = 1 / 3 / 6 fixed, adaptive and DFlash2 under one seed must give one token SHA and equal
# plain sampling; another seed must give another SHA. Cost: plain 1K decode at T = 0 / 1 / top_p 0.9.
# usage: t50.sh
# ASTRAL_T45_CANDIDATE selects a prebuilt executable and skips the shared build and unit tests.
# ASTRAL_NUMERIC_PROMPT_DIR and ASTRAL_NUMERIC_RUN_ROOT use the same inputs as t45_sha.sh.
set -u
source "$HOME/inkling-lab-v3/env.sh"
TOOLS=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd) || exit 1
A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"
AST="${ASTRAL_T45_CANDIDATE:-$LAB/src/astral/target/release/astral}"; PY="$LAB/venv/bin/python"
R="${ASTRAL_NUMERIC_RUN_ROOT:-$LAB/runs}/t50"
W=${ASTRAL_NUMERIC_PROMPT_DIR:-}
if [ -z "$W" ]; then
  W=$(cat "$LAB/runs/w2/LATEST") || exit 1
  W="$W/t13"
fi
mkdir -p "$R" || exit 1
O=$(mktemp -d "$R/$(date -u +%Y%m%dT%H%M%SZ)-sampling-XXXXXX") || exit 1
if [ -z "${ASTRAL_NUMERIC_RUN_ROOT:-}" ]; then echo "$O" > "$R/LATEST" || exit 1; fi
echo "$O"
rc=0
cp "$W/p00.ids" "$W/p05.ids" "$W/p10.ids" "$O/" || exit 1
guard || exit 3
if [ -z "${ASTRAL_T45_CANDIDATE:-}" ]; then
  ( cd "$LAB/src/astral" && export ASTRAL_CUDA_ARCHS=89 NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc" CUDA_PATH="$LAB/toolchains/cuda-12.8" PATH="$LAB/toolchains/cuda-12.8/bin:$PATH" && set -o pipefail && nice -n 10 cargo build --release 2>&1 | grep -E "^(error|warning: unused)|-->|Finished" && nice -n 10 cargo test --release -p astral-api 2>&1 | grep -E "^test result|FAILED|panicked|^error" | head -5 ) || exit 1
  guard || exit 3
fi
[ -x "$AST" ] || { echo "T50 executable missing: $AST" >&2; exit 1; }
{
  if [ -z "${ASTRAL_T45_CANDIDATE:-}" ]; then
    echo "Shared checkout at run time:"
    git -C "$LAB/src/astral" rev-parse HEAD
    git -C "$LAB/src/astral" status --short
  fi
  sha256sum "$AST" "$O/p00.ids" "$O/p05.ids" "$O/p10.ids"
} > "$O/identity.txt" || exit 1
cat "$O/identity.txt"
"$AST" selftest > "$O/selftest.txt" 2>&1; r=$?; echo "selftest rc=$r"; grep -E "ink_sample|chi2" "$O/selftest.txt" | head -12; [ $r = 0 ] || rc=1
ASTRAL_NUMERIC_PROMPT_DIR="$O" bash "$TOOLS/../t45/t45_sha.sh" > "$O/sha.out" 2>&1 || rc=1; tail -4 "$O/sha.out"
unset ASTRAL_SPEC_FORCE ASTRAL_SPEC_NO_CHECK ASTRAL_SPEC_FIXED ASTRAL_SPEC_SCORE_ROWS
for p in p00 p05; do for sp in 0.7,1.0 1.0,0.9; do
  for c in k1 k3 k6 burst df2 seed2; do
    e=(X=1); d="$MODELS/inkling-native"; k=6; seed=42
    case $c in k*) e=(ASTRAL_SPEC_FIXED=1); k=${c#k};; df2) d="$MODELS/dflash2"; k=7;; seed2) seed=43;; esac
    env "${e[@]}" ASTRAL_SAMPLE=$sp,$seed ASTRAL_SPEC_REPS=1 ASTRAL_SPEC_LOG="$O/$p.$sp.$c.rounds.jsonl" \
      "$AST" spec-generate "$A1" "$d" "$k" 256 "@$O/$p.ids" > "$O/$p.$sp.$c.txt" 2>&1 || { echo "$p $sp $c rc=$?"; rc=1; }
  done
done; done
"$PY" -I "$TOOLS/../t45/t45_tokens.py" "$O" --sampling || rc=1
bash "$TOOLS/t50_cost.sh" "$PY" "$AST" "$A1" "$LAB/runs/t17/inputs/ids.json" "$O" || rc=1
guard || exit 3
echo "rc=$rc"
if (( rc == 0 )); then echo T50_DONE; fi
exit "$rc"

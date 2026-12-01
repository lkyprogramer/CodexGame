#!/usr/bin/env bash
# T45 natural greedy equivalence for DSpark fixed k=1/3/6, adaptive and DFlash2 k=7.
# ASTRAL_T45_CANDIDATE selects a prebuilt executable.
# ASTRAL_NUMERIC_PROMPT_DIR overrides W2's latest T13 prompts.
# ASTRAL_NUMERIC_RUN_ROOT isolates outputs and leaves LATEST pointers untouched.
set -uo pipefail
source "$HOME/inkling-lab-v3/env.sh"
HERE=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd) || exit 1
AST="${ASTRAL_T45_CANDIDATE:-$LAB/src/astral/target/release/astral}"
A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"
R="${ASTRAL_NUMERIC_RUN_ROOT:-$LAB/runs}/t45"
[ -x "$AST" ] || { echo "T45 executable missing: $AST" >&2; exit 1; }
W=${ASTRAL_NUMERIC_PROMPT_DIR:-}
if [ -z "$W" ]; then
  W=$(cat "$LAB/runs/w2/LATEST") || exit 1
  W="$W/t13"
fi
mkdir -p "$R" || exit 1
O=$(mktemp -d "$R/$(date -u +%Y%m%dT%H%M%SZ)-sha-XXXXXX") || exit 1
if [ -z "${ASTRAL_NUMERIC_RUN_ROOT:-}" ]; then echo "$O" > "$R/LATEST" || exit 1; fi
echo "$O"
guard || exit 3
cp "$W/p00.ids" "$W/p05.ids" "$W/p10.ids" "$O/" || exit 1
{
  if [ -z "${ASTRAL_T45_CANDIDATE:-}" ]; then
    echo "Shared checkout at run time:"
    git -C "$LAB/src/astral" rev-parse HEAD
    git -C "$LAB/src/astral" status --short
  fi
  sha256sum "$AST" "$O/p00.ids" "$O/p05.ids" "$O/p10.ids"
} > "$O/identity.txt" || exit 1
unset ASTRAL_SPEC_FORCE ASTRAL_SPEC_NO_CHECK ASTRAL_SPEC_FIXED ASTRAL_SAMPLE ASTRAL_SPEC_SCORE_ROWS
rc=0
for p in p00 p05 p10; do
  for c in k1 k3 k6 burst df2; do
    case $c in
      k*) e=(ASTRAL_SPEC_FIXED=1); d="$MODELS/inkling-native"; k=${c#k};;
      burst) e=(X=1); d="$MODELS/inkling-native"; k=6;;
      df2) e=(X=1); d="$MODELS/dflash2"; k=7;;
    esac
    env "${e[@]}" ASTRAL_SPEC_REPS=1 ASTRAL_SPEC_LOG="$O/$p.$c.rounds.jsonl" \
      "$AST" spec-generate "$A1" "$d" "$k" 256 "@$O/$p.ids" > "$O/$p.$c.txt" 2>&1 || { echo "$p $c rc=$?"; rc=1; }
  done
done
"$LAB/venv/bin/python" -I "$HERE/t45_tokens.py" "$O" || rc=1
guard || exit 3
echo "rc=$rc" | tee "$O/STATUS"
exit "$rc"

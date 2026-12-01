#!/usr/bin/env bash
# usage: t45_verify.sh FROZEN_DIR CHECKPOINT BASELINE_ASTRAL [RAW_LOGIT_ATOL]
# Prepare FROZEN_DIR with t45_freeze.py. ASTRAL_T45_CANDIDATE can select a candidate executable.
# Executables run in the same one-query-row attention configuration by default. Set
# T45_ATTN_ROWS=4 or 8 to cover the production multi-row attention kernels explicitly.
# ASTRAL_NUMERIC_RUN_ROOT can isolate the run from the shared run tree.
set -euo pipefail
source "$HOME/inkling-lab-v3/env.sh"
A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"
AST="${ASTRAL_T45_CANDIDATE:-$LAB/src/astral/target/release/astral}"; PY="$LAB/venv/bin/python"
HERE=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
JUDGE="$HERE/t45_verify.py"
R="${ASTRAL_NUMERIC_RUN_ROOT:-$LAB/runs}/t45"
FIXTURE=${1:?frozen fixture directory required}
DRAFT=${2:?draft checkpoint required}; BASE=${3:?independent baseline executable required}; ATOL=${4:-0}
ATTN_ROWS=${T45_ATTN_ROWS:-1}
case "$ATTN_ROWS" in 1|4|8) ;; *) echo "T45_ATTN_ROWS must be 1, 4 or 8" >&2; exit 1;; esac
[ -x "$AST" ] && [ -x "$BASE" ] && [ -d "$DRAFT" ] || exit 1
mkdir -p "$R"
O=$(mktemp -d "$R/$(date -u +%Y%m%dT%H%M%SZ)-verify-XXXXXX")
cp "$FIXTURE/manifest.tsv" "$FIXTURE/source.json" "$O/"
read -r K TMAX < <("$PY" -I -c 'import json, sys; o = json.load(open(sys.argv[1])); print(o["k"], o["tmax"])' "$O/source.json")
guard || exit 3
{
  printf 'candidate %s\nbaseline %s\nmodel %s\ndraft %s\nattention rows %s\nprefill tmax %s\n' \
    "$AST" "$BASE" "$A1" "$DRAFT" "$ATTN_ROWS" "$TMAX"
  sha256sum "$AST" "$BASE" "$A1"
} > "$O/identity.txt"
args=("$O/manifest.tsv" "$O" --k "$K" --atol "$ATOL")
CONTEXT=$("$PY" -I "$JUDGE" freeze "${args[@]}" --source "$O/source.json" \
  --required-position 63 --required-position 64 --required-position 65 --required-position 2048)
run_astral() (
  while IFS= read -r name; do
    case "$name" in ASTRAL_*) unset "$name";; esac
  done < <(compgen -A export)
  export ASTRAL_TMAX="$TMAX" ASTRAL_ATTN_ROWS="$ATTN_ROWS" ASTRAL_SMALL_DP4A=1 ASTRAL_DUMP_CONTEXT="$CONTEXT"
  case "$1" in
    verify) shift; ASTRAL_SPEC_FIXED=1 ASTRAL_DUMP_VERIFY_ALL_ROWS=1 "$@";;
    decode) shift; ASTRAL_DUMP_KINDS=decode "$@";;
  esac
)
run_astral verify "$AST" dump-verify-logits "$A1" "$DRAFT" "$K" "$O/manifest.tsv" "$O/verify" > "$O/verify.log" 2>&1
"$PY" -I "$JUDGE" plan "${args[@]}"
run_astral decode "$BASE" dump-final-logits "$A1" "$O/decode.tsv" "$O/decode" > "$O/decode.log" 2>&1
for log in "$O/verify.log" "$O/decode.log"; do
  if [ "$(grep '^dump context ' "$log")" != "dump context $CONTEXT" ]; then
    echo "$log: executable did not attest the frozen context" >&2
    exit 1
  fi
done
"$PY" -I "$JUDGE" judge "${args[@]}" | tee "$O/verdict.txt"
guard || exit 3
echo "$O"

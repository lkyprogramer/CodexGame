#!/usr/bin/env bash
# usage: t45_verify.sh FROZEN_MANIFEST K CHECKPOINT [RAW_LOGIT_ATOL]
# Manifest columns: case, prefill length followed by requested lengths, token IDs.
# Lengths are 1-based consumed token counts. Include queries at 63/64/65 and 2048,
# and keep at least K+1 extra sequence tokens after each case's last requested length.
set -euo pipefail
source "$HOME/inkling-lab-v3/env.sh"
A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"
AST="$LAB/src/astral/target/release/astral"; PY="$LAB/venv/bin/python"
JUDGE="$LAB/pkg/tools/t45/t45_verify.py"
MANIFEST=${1:?frozen manifest required}; K=${2:?fixed draft count required}
DRAFT=${3:?draft checkpoint required}; ATOL=${4:-0}
mkdir -p "$LAB/runs/t45"
O=$(mktemp -d "$LAB/runs/t45/$(date -u +%Y%m%dT%H%M%SZ)-verify-XXXXXX")
cp "$MANIFEST" "$O/manifest.tsv"
guard || exit 3
{ git -C "$LAB/src/astral" rev-parse HEAD; git -C "$LAB/src/astral" status --short; sha256sum "$AST"; } > "$O/identity.txt"
args=("$O/manifest.tsv" "$O" --k "$K" --atol "$ATOL")
export ASTRAL_DUMP_CONTEXT
ASTRAL_DUMP_CONTEXT=$("$PY" -I "$JUDGE" freeze "${args[@]}" \
  --required-position 63 --required-position 64 --required-position 65 --required-position 2048)
unset ASTRAL_SAMPLE
ASTRAL_SPEC_FIXED=1 ASTRAL_DUMP_VERIFY_ALL_ROWS=1 \
  "$AST" dump-verify-logits "$A1" "$DRAFT" "$K" "$O/manifest.tsv" "$O/verify" > "$O/verify.log" 2>&1
"$PY" -I "$JUDGE" plan "${args[@]}"
ASTRAL_DUMP_KINDS=decode "$AST" dump-final-logits "$A1" "$O/decode.tsv" "$O/decode" > "$O/decode.log" 2>&1
"$PY" -I "$JUDGE" judge "${args[@]}" | tee "$O/verdict.txt"
guard || exit 3
echo "$O"

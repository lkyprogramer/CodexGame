#!/usr/bin/env bash
set -uo pipefail
source "$HOME/inkling-lab-v3/env.sh"
HERE=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd) || exit 1
guard || exit 3
A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"; AST="$LAB/src/astral/target/release/astral"; R="$LAB/runs"
W=$(cat "$R/w2/LATEST") || exit 1
O="$W/t13"
mkdir -p "$O" || exit 1
: > "$O/STATUS"
budget=$(python3 - "$W/seq/manifest.json" "$O" "$HERE/../t16/g2_cases.json" <<'PY'
import json
from pathlib import Path
import sys

manifest = json.loads(Path(sys.argv[1]).read_text())
contract = json.loads(Path(sys.argv[3]).read_text())
cases = manifest["cases"]
if [c["i"] for c in cases] != list(range(len(contract["prompt_lengths"]))) or [len(c["ids"]) for c in cases] != contract["prompt_lengths"]:
    sys.exit("unexpected V8 prompts in frozen W2 manifest")
for c in cases:
    (Path(sys.argv[2]) / f'p{c["i"]:02d}.ids').write_text(" ".join(map(str, c["ids"])))
print(contract["v8_tokens"])
PY
) || exit 1
rc=0
for f in "$O"/p*.ids; do
  i=$(basename "$f" .ids)
  ( unset ASTRAL_SPEC_FORCE ASTRAL_SPEC_NO_CHECK ASTRAL_SAMPLE
    ASTRAL_SPEC_SCORE_ROWS=1 "$AST" spec-generate "$A1" "$MODELS/inkling-native" 6 "$budget" "@$f"
  ) > "$O/spec_$i.txt" 2>&1
  r=$?
  printf '%s rc=%s\n' "$i" "$r" | tee -a "$O/STATUS"
  [ "$r" = 0 ] || rc=1
done
guard || exit 3
echo DONE >> "$O/STATUS"
exit "$rc"

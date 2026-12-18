#!/usr/bin/env bash
# Usage: t45_draft_pair.sh PROMPT_DIR BASELINE_ASTRAL CANDIDATE_ASTRAL
# Compile both executables with proposal logging. For the scratch experiment,
# vary only the DSpark workspace allocation change between the two builds.
set -euo pipefail
P=${1:?directory with frozen p00.ids, p05.ids and p10.ids required}
BASE=${2:?baseline executable required}
CAND=${3:?candidate executable required}
HERE=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
source "$HOME/inkling-lab-v3/env.sh"
A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"
DSP="$MODELS/inkling-native"
DF2="$MODELS/dflash2"
if ! { [ -x "$BASE" ] && [ -x "$CAND" ] && [ -f "$A1" ] && [ -f "$DSP/mtp.safetensors" ] && [ -f "$DF2/model.safetensors" ]; }; then
  echo "missing executable, A1, DSpark or DFlash2 input" >&2
  exit 2
fi
base_sha=$(sha256sum "$BASE")
cand_sha=$(sha256sum "$CAND")
if [ "${base_sha%% *}" = "${cand_sha%% *}" ]; then
  echo "baseline and candidate binaries have identical SHA256" >&2
  exit 1
fi
mkdir -p "$LAB/runs/t45"
O=$(mktemp -d "$LAB/runs/t45/$(date -u +%Y%m%dT%H%M%SZ)-draft-pair-XXXXXX")
cp "$P/p00.ids" "$P/p05.ids" "$P/p10.ids" "$O/"
{
  printf 'baseline %s\ncandidate %s\n' "$base_sha" "$cand_sha"
  stat -c '%s %y %n' "$A1" "$DSP/mtp.safetensors" "$DF2/model.safetensors"
  sha256sum "$MODELS/models.lock.json" "$DSP/config.json" "$DF2/config.json" "$O"/*.ids
} > "$O/identity.txt"
echo "$O"
guard || exit 3

run_spec() (
  local stem=$1 ast=$2 draft=$3 k=$4 ids=$5 name
  while IFS= read -r name; do
    case "$name" in ASTRAL_*) unset "$name";; esac
  done < <(compgen -A export)
  ASTRAL_TMAX=2048 ASTRAL_SPEC_FIXED=1 ASTRAL_SPEC_REPS=1 ASTRAL_SPEC_LOG_PROPOSALS=1 \
    ASTRAL_SPEC_LOG="$stem.rounds.jsonl" "$ast" spec-generate "$A1" "$draft" "$k" 256 "@$ids" > "$stem.txt" 2>&1
)
for p in p00 p05 p10; do
  for draft in dspark dflash2; do
    case $draft in
      dspark) d=$DSP; k=6;;
      dflash2) d=$DF2; k=7;;
    esac
    run_spec "$O/$p.$draft.baseline" "$BASE" "$d" "$k" "$O/$p.ids"
    run_spec "$O/$p.$draft.candidate" "$CAND" "$d" "$k" "$O/$p.ids"
  done
done
"$LAB/venv/bin/python" -I "$HERE/t45_tokens.py" "$O" --paired-draft | tee "$O/verdict.txt"
guard || exit 3

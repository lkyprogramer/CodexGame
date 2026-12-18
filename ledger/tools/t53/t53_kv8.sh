#!/usr/bin/env bash
# Run only the F16/KV8 A/B on one binary, in a fresh output directory.
# usage: t53_kv8.sh BIN (set OUT to choose the new directory)
set -euo pipefail
exec bash "$(dirname "$0")/t53.sh" "$1" "$1" kv8

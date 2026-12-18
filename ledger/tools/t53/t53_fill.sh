#!/usr/bin/env bash
# Re-run only the 130944-token DSpark pair and the interleaved T21 B/A rounds.
# usage: t53_fill.sh CUR OLD (OUT selects a fresh output directory)
set -euo pipefail
bash "$(dirname "$0")/t53.sh" "$1" "$2" "fill t21"
echo FILL_DONE

#!/usr/bin/env bash
# Cold prefill at 33768 / 130944 / 204800, with CUDA API traces and unprofiled twins.
# usage: t53_pf.sh BIN (OUT selects a fresh output directory)
set -euo pipefail
bash "$(dirname "$0")/t53.sh" "$1" "$1" pf
echo "PF rc=0"

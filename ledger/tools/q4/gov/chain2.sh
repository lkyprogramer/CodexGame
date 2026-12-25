#!/usr/bin/env bash
# chain2.sh <name> <sha8> <old sha8>: selftest, then replay arms old/new/old under the preset with the limits check, then the HTTP gate.
cd "$HOME/inkling-lab-v3" || exit 1
source env.sh > /dev/null 2>&1
mkdir -p runs/q4/gov/$1st; ASTRAL_CUDA_ARCHS=89 runs/q4/bin/astral-q4-$2 selftest > runs/q4/gov/$1st/selftest.txt 2>&1; echo "rc=$?" >> runs/q4/gov/$1st/selftest.txt
RUNSH=scratch/gov/run.preset.sh bash scratch/gov/gate.sh "$1" "a1|runs/q4/bin/astral-q4-$3||pi" "b1|runs/q4/bin/astral-q4-$2||pi,par4,check,ref,lim" > /dev/null 2>&1
bash scratch/gov/http.sh "$1h" "runs/q4/bin/astral-q4-$2" "$HOME/qwen4-prod/draft/dflash2-ft-d2f2892f" > /dev/null 2>&1
echo CHAIN_DONE > "runs/q4/gov/$1.chain"

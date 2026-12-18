#!/usr/bin/env bash
# v3.0.455 P0 A/B confirmation: q4_pa_run_v4.sh once per argument, in the given order; each argument is "<tag> <reps> <pi wrapper>
# <lookup> <tiers>". A run that does not finish stops the chain.
# usage (from $LAB): (setsid bash scratch/q4_pa_ab_chain2.sh <log name> "<spec>" ["<spec>" ...] > /dev/null 2>&1 < /dev/null &)
set -u
cd "$HOME/inkling-lab-v3" || exit 1
L="runs/q4/pa/${1:?log name}.txt"; shift; mkdir -p runs/q4/pa
for spec in "$@"; do
  set -- $spec
  echo "$(date +%T) start $spec" >> "$L"
  bash scratch/q4_pa_run_v4.sh "$@" > /dev/null 2>&1 < /dev/null
  rc=$?
  echo "$(date +%T) end $1 rc=$rc $(tail -n 1 "runs/q4/pa/$1/run.txt" 2>/dev/null)" >> "$L"
  grep -q PA_RUN_DONE "runs/q4/pa/$1/run.txt" 2>/dev/null || { echo "$(date +%T) stop: $1 did not finish" >> "$L"; exit 1; }
  sleep 15
done
echo "$(date +%T) AB_CHAIN_DONE" >> "$L"

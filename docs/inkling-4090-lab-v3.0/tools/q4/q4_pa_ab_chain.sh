#!/usr/bin/env bash
# v3.0.455 P0 A/B: q4_pa_run_v4.sh four times, one after another, on fork 009a130 (astral-q4-009a130a), 3 reps each:
# greedy pi (pi-pa) on tier B with ASTRAL_Q4_LOOKUP off and 8, then the release sampling (pi-pa-s) on tiers A and B off and 8.
# A run that does not finish (its guard, prod active, GPU busy, server) stops the chain.
# usage (from $LAB): (setsid bash scratch/q4_pa_ab_chain.sh [prefix] > /dev/null 2>&1 < /dev/null &)
set -u
cd "$HOME/inkling-lab-v3" || exit 1
P=${1:-ab}; L="runs/q4/pa/${P}_chain.txt"; mkdir -p runs/q4/pa
for spec in "${P}_g_off 3 pi-pa 0 b" "${P}_g_on 3 pi-pa 8 b" "${P}_s_off 3 pi-pa-s 0 ab" "${P}_s_on 3 pi-pa-s 8 ab"; do
  set -- $spec
  echo "$(date +%T) start $spec" >> "$L"
  bash scratch/q4_pa_run_v4.sh "$@" > /dev/null 2>&1 < /dev/null
  rc=$?
  echo "$(date +%T) end $1 rc=$rc $(tail -n 1 "runs/q4/pa/$1/run.txt" 2>/dev/null)" >> "$L"
  grep -q PA_RUN_DONE "runs/q4/pa/$1/run.txt" 2>/dev/null || { echo "$(date +%T) stop: $1 did not finish" >> "$L"; exit 1; }
  sleep 15
done
echo "$(date +%T) AB_CHAIN_DONE" >> "$L"

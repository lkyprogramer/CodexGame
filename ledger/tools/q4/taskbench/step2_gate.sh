#!/usr/bin/env bash
# Task bench, step 2: the engine that reports reasoning_tokens (52f00d6) against the deployed one, then the calibration. Production stays stopped.
# usage (from $LAB): (setsid bash scratch/taskbench/step2_gate.sh > /dev/null 2>&1 < /dev/null &)
set -u
cd "$HOME/inkling-lab-v3" || exit 1
PROD=openclaw-qwen38-next.service; R=runs/q4/gov/usage52
until grep -q FINAL_DONE runs/q4/final516/STATUS; do sleep 20; done
sleep 5; [ "$(systemctl is-active $PROD)" = inactive ] || sudo -n /usr/bin/systemctl stop $PROD
for _ in $(seq 60); do [ "$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)" -lt 1000 ] && break; sleep 2; done
bash scratch/gov/gate.sh usage52 "F|$HOME/qwen4-prod/bin/astral||ref,par4,check,pi" "N|runs/q4/bin/astral-q4-52f00d60||ref,par4,check,pi"
python3 -IB scratch/v2/q4_v2_487_replay.py same $R/F_pi.jsonl $R/N_pi.jsonl > $R/same_pi.txt 2>&1
exec bash scratch/taskbench/calib.sh "$HOME/taskbench/runs/cal1" "1 2 3 4 5"

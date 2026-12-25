#!/usr/bin/env bash
# Task bench, steps 4b, 5 and 6, after the attribution run: the rebuilt task five times, then the replay arms. Production must stay stopped.
# A = production (binary, draft); B = the published draft before fine-tuning; C = the next engine candidate. Order A B C A A C B A: every arm has the same mean position.
# Decided before the run: self-check {1,8} against {4,5} must be within 0.99-1.01, else B and C are not read.
# usage (from $LAB): (setsid bash scratch/taskbench/steps56.sh > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" > /dev/null 2>&1
cd "$LAB" || exit 1
R=$HOME/taskbench/runs; O=$R/replay; T=scratch/taskbench; P=$HOME/qwen4-prod
until grep -q ATTR_DONE runs/q4/qattr/STATUS 2> /dev/null; do pgrep -f 'final/[q]uality_attr.sh' > /dev/null || { echo "attribution ended without ATTR_DONE" >> "$O/STATUS"; break; }; sleep 20; done
bash $T/calib.sh "$R/cal1h" "1 2 3 4 5" j-hot-cache
OLD="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"; A="A|$P/bin/astral|-|"; B="B|$P/bin/astral|$OLD|"; C="C|runs/q4/bin/astral-q4-52f00d60|-|"
head -2 "$O/set_v1.jsonl" > "$O/smoke.jsonl"
bash $T/tb_replay.sh "$O/smoke" "$O/smoke.jsonl" "$B" "$C" || { echo "smoke failed: STOP" >> "$O/STATUS"; exit 1; }
bash $T/tb_replay.sh "$O/v1" "$O/set_v1.jsonl" "$A" "$B" "$C" "$A" "$A" "$C" "$B" "$A"
echo "$(date -u +%FT%TZ) STEPS_DONE rc=$?" >> "$O/STATUS"

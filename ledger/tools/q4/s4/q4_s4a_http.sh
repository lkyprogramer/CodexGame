#!/usr/bin/env bash
# v3.0.491 S4-a deploy, step 1: the real-client HTTP gate (q4_sched_http.sh, PI_WRAP=pi-pa, as v3.0.479 and v3.0.485) on a lab server
# with the fork b0399f7 binary (astral-q4-b0399f78: ASTRAL_Q4_SAMPLE_SEL finds the sampling candidates and the top_k narrowing on the
# device in one host round trip) and the production switches (v3.0.485 set) plus ASTRAL_Q4_SAMPLE_SEL=1. Waits until the production
# request log has been idle at least 120 s before q4_sched_http.sh stops production; that script starts it again. Then http_sum.py +
# sched_http_sum.py and tb_sum.py as in v3.0.485.
# usage (from $LAB): (setsid bash scratch/s4a/q4_s4a_http.sh > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
cd "$LAB" || exit 1
O="$LAB/runs/q4/s4ahttp"; [ -e "$O" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$O"
B="$LAB/runs/q4/bin/astral-q4-b0399f78"; RL="$HOME/qwen4-prod/logs/requests.jsonl"
[ "$(sha256sum "$B" | cut -d' ' -f1)" = be3237625d5e626f2b9c055591ab222200d478c283151e65390b33276c3ffed4 ] || { echo "binary sha mismatch" > "$O/WRAP.txt"; exit 1; }
for _ in $(seq 30); do idle=$(( $(date +%s) - $(stat -c %Y "$RL") )); [ "$idle" -ge 120 ] && break; sleep 30; done
[ "$idle" -ge 120 ] || { echo "request log busy (idle $idle s): not stopping production" > "$O/WRAP.txt"; exit 1; }
echo "$(date +%T) request log idle ${idle}s" > "$O/WRAP.txt"
PI_WRAP=pi-pa bash scratch/sched/q4_sched_http.sh "$B" "$O" ASTRAL_Q4_HOST_PARK=30720 ASTRAL_Q4_DROP_LOAD_CACHE=1 ASTRAL_SCHED=1 \
  ASTRAL_Q4_PREFIX_POOL=12 ASTRAL_Q4_DEFAULT_SAMPLING=1 ASTRAL_Q4_THINKING_BUDGET=16384 ASTRAL_Q4_Q6MMA_PIPE=1 ASTRAL_Q4_SAMPLE_SEL=1
echo "$(date +%T) http gate rc=$?; run_lab.sh sets the pipe: $(grep -c 'ASTRAL_Q4_Q6MMA_PIPE=1' "$O/run_lab.sh"), sel: $(grep -c 'ASTRAL_Q4_SAMPLE_SEL=1' "$O/run_lab.sh")" >> "$O/WRAP.txt"
{ python3 -IB scratch/hp/http_sum.py "$O"; python3 -IB scratch/sched/sched_http_sum.py "$O"; } > "$O/http_sum.txt" 2>&1
python3 -IB scratch/tb/tb_sum.py http "$O" > "$O/think.txt" 2>&1
echo "$(date +%T) S4AHTTP_DONE" >> "$O/WRAP.txt"

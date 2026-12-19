#!/usr/bin/env bash
# v3.0.479 V1 deploy, step 1: the real-client HTTP gate (q4_sched_http.sh of v3.0.462, PI_WRAP as v3.0.464 / v3.0.465) on a lab
# server with the fork 9f075d4 binary (astral-q4-9f075d42), the production switches and ASTRAL_Q4_Q6MMA_PIPE=1. Waits until the
# production request log has been idle at least 120 s (up to 15 minutes) before q4_sched_http.sh stops production; that script
# starts it again (left stopped only if the driver guard fails). Then http_sum.py + sched_http_sum.py into http_sum.txt and
# tb_sum.py http (thinking tokens, forced closings) into think.txt.
# usage (from $LAB): (setsid bash scratch/v1/q4_v1_479_http.sh > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
cd "$LAB" || exit 1
O="$LAB/runs/q4/v1http"; [ -e "$O" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$O"
B="$LAB/runs/q4/bin/astral-q4-9f075d42"; RL="$HOME/qwen4-prod/logs/requests.jsonl"
[ "$(sha256sum "$B" | cut -d' ' -f1)" = b68e685583c2206c5952e8920ae4a03a2d63e8a456133ad4951531fc1ce914ef ] || { echo "binary sha mismatch" > "$O/WRAP.txt"; exit 1; }
for _ in $(seq 30); do idle=$(( $(date +%s) - $(stat -c %Y "$RL") )); [ "$idle" -ge 120 ] && break; sleep 30; done
[ "$idle" -ge 120 ] || { echo "request log busy (idle $idle s): not stopping production" > "$O/WRAP.txt"; exit 1; }
echo "$(date +%T) request log idle ${idle}s" > "$O/WRAP.txt"
PI_WRAP=pi-pa bash scratch/sched/q4_sched_http.sh "$B" "$O" ASTRAL_Q4_HOST_PARK=30720 ASTRAL_Q4_DROP_LOAD_CACHE=1 ASTRAL_SCHED=1 \
  ASTRAL_Q4_PREFIX_POOL=12 ASTRAL_Q4_DEFAULT_SAMPLING=1 ASTRAL_Q4_THINKING_BUDGET=16384 ASTRAL_Q4_Q6MMA_PIPE=1
echo "$(date +%T) http gate rc=$?; run_lab.sh sets the pipe: $(grep -c 'ASTRAL_Q4_Q6MMA_PIPE=1' "$O/run_lab.sh")" >> "$O/WRAP.txt"
{ python3 -IB scratch/hp/http_sum.py "$O"; python3 -IB scratch/sched/sched_http_sum.py "$O"; } > "$O/http_sum.txt" 2>&1
python3 -IB scratch/tb/tb_sum.py http "$O" > "$O/think.txt" 2>&1
echo "$(date +%T) V1HTTP_DONE" >> "$O/WRAP.txt"

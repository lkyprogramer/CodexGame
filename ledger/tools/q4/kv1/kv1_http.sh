#!/usr/bin/env bash
# KV-1 (step 1 of the concurrent decode plan): the real-client HTTP gate (q4_sched_http.sh, PI_WRAP=pi-pa, as v3.0.493) on a lab
# server with the fork 4457dbb binary, the production switches and ASTRAL_Q4_KVPOOL=5120. Waits until the production request log has
# been idle at least 120 s, stops production once and starts it again at the end (q4_sched_http.sh).
# usage (from $LAB): (setsid bash scratch/kv1/http.sh > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
cd "$LAB" || exit 1
O="$LAB/runs/q4/kv1/kv1http"; [ -e "$O" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$O"
B="$LAB/runs/q4/bin/astral-q4-4457dbb7"; RL="$HOME/qwen4-prod/logs/requests.jsonl"
[ "$(sha256sum "$B" | cut -d' ' -f1)" = 16430d34330932b1a9197afb64a8be75b958d58a0fff907f96f9d5ecf4a9f94b ] || { echo "binary sha mismatch" > "$O/WRAP.txt"; exit 1; }
for _ in $(seq 30); do idle=$(( $(date +%s) - $(stat -c %Y "$RL") )); [ "$idle" -ge 120 ] && break; sleep 30; done
[ "$idle" -ge 120 ] || { echo "request log busy (idle $idle s): not stopping production" > "$O/WRAP.txt"; echo KV1HTTP_DONE >> "$O/WRAP.txt"; exit 1; }
echo "$(date +%T) request log idle $idle s" > "$O/WRAP.txt"
PI_WRAP=pi-pa bash scratch/sched/q4_sched_http.sh "$B" "$O" ASTRAL_Q4_HOST_PARK=30720 ASTRAL_Q4_DROP_LOAD_CACHE=1 ASTRAL_SCHED=1 \
  ASTRAL_Q4_PREFIX_POOL=12 ASTRAL_Q4_DEFAULT_SAMPLING=1 ASTRAL_Q4_THINKING_BUDGET=16384 ASTRAL_Q4_Q6MMA_PIPE=1 ASTRAL_Q4_SAMPLE_SEL=1 ASTRAL_Q4_KVPOOL=5120
echo "$(date +%T) http gate rc=$?" >> "$O/WRAP.txt"
{ python3 -IB scratch/hp/http_sum.py "$O"; python3 -IB scratch/sched/sched_http_sum.py "$O"; } > "$O/http_sum.txt" 2>&1
python3 -IB scratch/tb/tb_sum.py http "$O" > "$O/think.txt" 2>&1
echo "$(date +%T) production $(systemctl is-active openclaw-qwen38-next.service)" >> "$O/WRAP.txt"
echo KV1HTTP_DONE >> "$O/WRAP.txt"

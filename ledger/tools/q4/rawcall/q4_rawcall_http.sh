#!/usr/bin/env bash
# v3.0.485 raw tool-call fix, step 1: the real-client HTTP gate (q4_sched_http.sh, PI_WRAP=pi-pa, as v3.0.479) on a lab server with the
# fork 11f28ca binary (astral-q4-11f28ca7: Qwen4 tool calls that do not parse go to the client raw instead of failing the request) and
# the production switches (v3.0.479 set). Waits until the production request log has been idle at least 120 s before q4_sched_http.sh
# stops production; that script starts it again. Then http_sum.py + sched_http_sum.py and tb_sum.py as in v3.0.479.
# usage (from $LAB): (setsid bash scratch/rawcall/q4_rawcall_http.sh > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
cd "$LAB" || exit 1
O="$LAB/runs/q4/rawhttp"; [ -e "$O" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$O"
B="$LAB/runs/q4/bin/astral-q4-11f28ca7"; RL="$HOME/qwen4-prod/logs/requests.jsonl"
[ "$(sha256sum "$B" | cut -d' ' -f1)" = 35816a6553e9f6fbcaaa9ef48ce3eadcea68a451a3b89386d68d3665fff43ee5 ] || { echo "binary sha mismatch" > "$O/WRAP.txt"; exit 1; }
for _ in $(seq 30); do idle=$(( $(date +%s) - $(stat -c %Y "$RL") )); [ "$idle" -ge 120 ] && break; sleep 30; done
[ "$idle" -ge 120 ] || { echo "request log busy (idle $idle s): not stopping production" > "$O/WRAP.txt"; exit 1; }
echo "$(date +%T) request log idle ${idle}s" > "$O/WRAP.txt"
PI_WRAP=pi-pa bash scratch/sched/q4_sched_http.sh "$B" "$O" ASTRAL_Q4_HOST_PARK=30720 ASTRAL_Q4_DROP_LOAD_CACHE=1 ASTRAL_SCHED=1 \
  ASTRAL_Q4_PREFIX_POOL=12 ASTRAL_Q4_DEFAULT_SAMPLING=1 ASTRAL_Q4_THINKING_BUDGET=16384 ASTRAL_Q4_Q6MMA_PIPE=1
echo "$(date +%T) http gate rc=$?; run_lab.sh sets the pipe: $(grep -c 'ASTRAL_Q4_Q6MMA_PIPE=1' "$O/run_lab.sh")" >> "$O/WRAP.txt"
{ python3 -IB scratch/hp/http_sum.py "$O"; python3 -IB scratch/sched/sched_http_sum.py "$O"; } > "$O/http_sum.txt" 2>&1
python3 -IB scratch/tb/tb_sum.py http "$O" > "$O/think.txt" 2>&1
echo "$(date +%T) RAWHTTP_DONE" >> "$O/WRAP.txt"

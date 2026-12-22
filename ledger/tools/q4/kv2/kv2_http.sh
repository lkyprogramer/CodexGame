#!/usr/bin/env bash
# KV-2 (step 2 of the concurrent decode plan): the real-client HTTP gate on a lab server with the production switches, ASTRAL_Q4_KVPOOL=5120
# and ASTRAL_Q4_SESSIONS=4: q4_sched_http.sh (pi main session, pi and Codex subagents, as v3.0.496) and one step more, in which three
# pi clients run at once and one of them hands out three subagents in parallel (sched_http2.sh, made by kv2_http_make.py). Waits
# until the production request log has been idle at least 120 s, stops production once and starts it again at the end.
# usage (from $LAB): (setsid bash scratch/kv2/http.sh <out name> <binary> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
cd "$LAB" || exit 1
O="$LAB/runs/q4/kv2/${1:?}"; B=${2:?}; [ -e "$O" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$O"
RL="$HOME/qwen4-prod/logs/requests.jsonl"
for _ in $(seq 30); do idle=$(( $(date +%s) - $(stat -c %Y "$RL") )); [ "$idle" -ge 120 ] && break; sleep 30; done
[ "$idle" -ge 120 ] || { echo "request log busy (idle $idle s): not stopping production" > "$O/WRAP.txt"; echo KV2HTTP_DONE >> "$O/WRAP.txt"; exit 1; }
echo "$(date +%T) request log idle $idle s; binary $(sha256sum "$B" | cut -d' ' -f1)" > "$O/WRAP.txt"
PI_WRAP=pi-pa bash scratch/kv2/sched_http2.sh "$B" "$O" ASTRAL_Q4_HOST_PARK=30720 ASTRAL_Q4_DROP_LOAD_CACHE=1 ASTRAL_SCHED=1 \
  ASTRAL_Q4_PREFIX_POOL=12 ASTRAL_Q4_DEFAULT_SAMPLING=1 ASTRAL_Q4_THINKING_BUDGET=16384 ASTRAL_Q4_Q6MMA_PIPE=1 ASTRAL_Q4_SAMPLE_SEL=1 ASTRAL_Q4_KVPOOL=5120 ASTRAL_Q4_SESSIONS=4
echo "$(date +%T) http gate rc=$?" >> "$O/WRAP.txt"
{ python3 -IB scratch/hp/http_sum.py "$O"; python3 -IB scratch/sched/sched_http_sum.py "$O"; } > "$O/http_sum.txt" 2>&1
python3 -IB scratch/tb/tb_sum.py http "$O" > "$O/think.txt" 2>&1
python3 -IB scratch/kv2/turns.py moves "$O/requests.jsonl" > "$O/moves.txt" 2>&1
echo "$(date +%T) production $(systemctl is-active openclaw-qwen38-next.service)" >> "$O/WRAP.txt"
echo KV2HTTP_DONE >> "$O/WRAP.txt"

#!/usr/bin/env bash
# The security fix batches 1-3 (v3.0.506): the real-client HTTP gate of KV-2 / KV-3 (sched_http2.sh, 14 steps, three pi clients and three
# subagents at once) on the binary that is to be deployed, with production's run.sh as it is (hp_serve.sh takes the switches of its PARK
# line from EXTRA: the same values). Waits until the production request log has been idle at least 120 s, stops production once and starts
# it again at the end.
# usage (from $LAB): (setsid bash scratch/secfix/secfix_http.sh <out name> <binary> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
cd "$LAB" || exit 1
O="$LAB/runs/q4/secfix/${1:?}"; B=${2:?}; [ -e "$O" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$O"
RL="$HOME/qwen4-prod/logs/requests.jsonl"
for _ in $(seq 30); do idle=$(( $(date +%s) - $(stat -c %Y "$RL") )); [ "$idle" -ge 120 ] && break; sleep 30; done
[ "$idle" -ge 120 ] || { echo "request log busy (idle $idle s): not stopping production" > "$O/WRAP.txt"; echo SECHTTP_DONE >> "$O/WRAP.txt"; exit 1; }
echo "$(date +%T) request log idle $idle s; binary $(sha256sum "$B" | cut -d' ' -f1); run.sh $(sha256sum "$HOME/qwen4-prod/run.sh" | cut -c1-16)" > "$O/WRAP.txt"
PI_WRAP=pi-pa bash scratch/kv2/sched_http2.sh "$B" "$O" ASTRAL_Q4_HOST_PARK=30720 ASTRAL_Q4_DROP_LOAD_CACHE=1 ASTRAL_SCHED=1 \
  ASTRAL_Q4_PREFIX_POOL=12 ASTRAL_Q4_DEFAULT_SAMPLING=1 ASTRAL_Q4_THINKING_BUDGET=16384
echo "$(date +%T) http gate rc=$?" >> "$O/WRAP.txt"
{ python3 -IB scratch/hp/http_sum.py "$O"; python3 -IB scratch/sched/sched_http_sum.py "$O"; } > "$O/http_sum.txt" 2>&1
grep -E 'KV pool|one verify|drawn at|take turns|draft attached|several conversations|tables mapped' "$O/serve.txt" > "$O/switches.txt"
diff <(grep '^export\|^D=\|^M=' "$HOME/qwen4-prod/run.sh" | tr ' ' '\n' | sort) <(grep '^export\|^D=\|^M=' "$O/run_lab.sh" | tr ' ' '\n' | sort) | grep '^[<>]' | sed "s#$HOME#~#g" > "$O/env_diff.txt"
echo "$(date +%T) production $(systemctl is-active openclaw-qwen38-next.service)" >> "$O/WRAP.txt"
echo SECHTTP_DONE >> "$O/WRAP.txt"

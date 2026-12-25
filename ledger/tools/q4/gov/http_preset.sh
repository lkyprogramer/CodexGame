#!/usr/bin/env bash
# The real-client HTTP gate of KV-2 / KV-3 (14 steps, three pi clients and three subagents at once) on the candidate: production's run.sh with the
# new switches and the draft that is to be deployed. Production must be stopped already and stays stopped.
# usage (from $LAB): bash scratch/n24/http.sh <out name> <binary> <draft dir> [NAME=VALUE ...]
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
cd "$LAB" || exit 1
O="$LAB/runs/q4/gov/${1:?}"; B=$(realpath "${2:?}"); DD=$(realpath "${3:?}"); shift 3; [ -e "$O" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$O"
echo "$(date +%T) binary $(sha256sum "$B" | cut -d' ' -f1); draft $(sha256sum "$DD/model.safetensors" | cut -d' ' -f1); run.sh $(sha256sum "$HOME/qwen4-prod/run.sh" | cut -c1-16)" > "$O/WRAP.txt"
export RUNSH=$(realpath "${RUNSH:-scratch/gov/run.preset.sh}")
PI_WRAP=pi-pa bash scratch/gov/http2.sh "$B" "$O" ASTRAL_Q4_HOST_PARK=30720 ASTRAL_Q4_DROP_LOAD_CACHE=1 ASTRAL_SCHED=1 \
  ASTRAL_Q4_PREFIX_POOL=12 ASTRAL_Q4_DEFAULT_SAMPLING=1 ASTRAL_Q4_THINKING_BUDGET=16384 "$@" D="$DD"
echo "$(date +%T) http gate rc=$?" >> "$O/WRAP.txt"
{ python3 -IB scratch/hp/http_sum.py "$O"; python3 -IB scratch/sched/sched_http_sum.py "$O"; } > "$O/http_sum.txt" 2>&1
grep -E 'KV pool|one verify|drawn at|take turns|draft attached|several conversations|tables mapped|shared prefix' "$O/serve.txt" > "$O/switches.txt"
SP=$(cat "$O/server.pid" 2>/dev/null)
diff <(grep '^export\|^D=\|^M=' "$HOME/qwen4-prod/run.sh" | tr ' ' '\n' | sort) <(grep '^export\|^D=\|^M=' "$O/run_lab.sh" | tr ' ' '\n' | sort) | grep '^[<>]' | sed "s#$HOME#~#g" > "$O/env_diff.txt"
echo "$(date +%T) production $(systemctl is-active openclaw-qwen38-next.service)" >> "$O/WRAP.txt"
echo N24HTTP_DONE >> "$O/WRAP.txt"

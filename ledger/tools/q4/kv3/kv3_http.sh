#!/usr/bin/env bash
# KV-3 (merged rows, drawn drafts, fine-tuned draft): the real-client HTTP gate of KV-2 (kv2_http.sh, 14 steps, three pi clients and
# three subagents at once) on the candidate: production's run.sh with the KV-3 switches and the draft directory that is to be deployed
# (EXTRA is appended to an export line of run.sh, so D=<dir> there replaces the draft). Waits until the production request log has been
# idle at least 120 s, stops production once and starts it again at the end.
# usage (from $LAB): (setsid bash scratch/kv3/kv3_http.sh <out name> <binary> <draft dir> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
cd "$LAB" || exit 1
O="$LAB/runs/q4/kv3/${1:?}"; B=${2:?}; DD=${3:?}; [ -e "$O" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$O"
[ -s "$DD/model.safetensors" ] && [ -s "$DD/config.json" ] || { echo "no draft in $DD" > "$O/WRAP.txt"; echo KV3HTTP_DONE >> "$O/WRAP.txt"; exit 1; }
RL="$HOME/qwen4-prod/logs/requests.jsonl"
for _ in $(seq 30); do idle=$(( $(date +%s) - $(stat -c %Y "$RL") )); [ "$idle" -ge 120 ] && break; sleep 30; done
[ "$idle" -ge 120 ] || { echo "request log busy (idle $idle s): not stopping production" > "$O/WRAP.txt"; echo KV3HTTP_DONE >> "$O/WRAP.txt"; exit 1; }
echo "$(date +%T) request log idle $idle s; binary $(sha256sum "$B" | cut -d' ' -f1); draft $(sha256sum "$DD/model.safetensors" | cut -d' ' -f1)" > "$O/WRAP.txt"
PI_WRAP=pi-pa bash scratch/kv2/sched_http2.sh "$B" "$O" ASTRAL_Q4_HOST_PARK=30720 ASTRAL_Q4_DROP_LOAD_CACHE=1 ASTRAL_SCHED=1 \
  ASTRAL_Q4_PREFIX_POOL=12 ASTRAL_Q4_DEFAULT_SAMPLING=1 ASTRAL_Q4_THINKING_BUDGET=16384 ASTRAL_Q4_KVPOOL=5120 ASTRAL_Q4_SESSIONS=4 \
  ASTRAL_Q4_LAZY=1 ASTRAL_Q4_MERGE=8 ASTRAL_Q4_LAZY_DRAFT=1 ASTRAL_Q4_CAND_AHEAD=1 ASTRAL_Q4_ROW_MAP=1 ASTRAL_Q4_DRAFT_TEMP=0.7 \
  ASTRAL_Q4_SPEC_SAMPLE_LEAD=0 D="$DD"
echo "$(date +%T) http gate rc=$?" >> "$O/WRAP.txt"
{ python3 -IB scratch/hp/http_sum.py "$O"; python3 -IB scratch/sched/sched_http_sum.py "$O"; } > "$O/http_sum.txt" 2>&1
grep -E 'one verify|drawn at|take turns|draft attached|with the next proposal|tables mapped' "$O/serve.txt" > "$O/switches.txt"
grep -o -- '--draft [^ ]*' "$O/run_lab.sh" >> "$O/switches.txt"; grep -o ' D=[^ ]*' "$O/run_lab.sh" | sed "s#$HOME#~#" >> "$O/switches.txt"
echo "$(date +%T) production $(systemctl is-active openclaw-qwen38-next.service)" >> "$O/WRAP.txt"
echo KV3HTTP_DONE >> "$O/WRAP.txt"

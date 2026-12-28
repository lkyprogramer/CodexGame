#!/usr/bin/env bash
# Task bench v2: one run on a lab server (18355). Production must be stopped already; this script never stops or starts it.
# usage: BIN=<engine> LEASE=<text of runs/q4/.gpu-maintenance/owner> v2_live.sh <out dir> "<reps>" [task ...]      no task: all 55 of v2.json
set -u
source "$HOME/inkling-lab-v3/env.sh" > /dev/null 2>&1
cd "$LAB" || exit 1
S=$LAB/scratch/taskbench; OUT=$1 REPS=$2; shift 2; [ $# -gt 0 ] || set -- $(python3 -c 'import json,sys; print(*[t["task"] for t in json.load(open(sys.argv[1]))["tasks"]])' "$S/v2.json"); mkdir -p "$OUT"; P=$HOME/qwen4-prod; PROD=openclaw-qwen38-next.service; BIN=$(realpath "$BIN")
export TASKS=$HOME/taskbench/v2
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$OUT/STATUS"; }
[ "$(cat runs/q4/.gpu-maintenance/owner)" = "${LEASE:?}" ] || { log "not the owner"; exit 1; }
[ "$(systemctl is-active "$PROD")" = inactive ] || { log "production not stopped"; exit 1; }
for _ in $(seq 60); do [ "$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)" -lt 1024 ] && break; sleep 2; done
[ "$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)" -lt 1024 ] || { log "GPU busy: STOP"; exit 1; }
guard > "$OUT/guard_before.txt" 2>&1 || { log "guard: STOP"; exit 3; }
sed -e 's#^export ASTRAL_REQUEST_LOG=.*#export ASTRAL_REQUEST_LOG="$TB_LOG" ASTRAL_REQUEST_LOG_ROUNDS=1#' -e 's#--port 18343#--port 18355#' -e 's#^exec "$P/bin/astral" #exec "$TB_BIN" #' "$P/run.sh" > "$OUT/lab_run.sh"
[ "$(diff "$P/run.sh" "$OUT/lab_run.sh" | grep -c '^>')" = 2 ] && grep -q -- '--port 18355' "$OUT/lab_run.sh" && grep -q TB_LOG "$OUT/lab_run.sh" && grep -q TB_BIN "$OUT/lab_run.sh" || { log "run.sh not as expected"; exit 1; }
TB_LOG=$OUT/requests.jsonl TB_BIN=$BIN setsid bash "$OUT/lab_run.sh" > "$OUT/server.log" 2>&1 < /dev/null & SP=$!
down() { kill -TERM -- -$SP 2>/dev/null; kill -TERM $SP 2>/dev/null; pkill -TERM -P $SP 2>/dev/null; }
trap down EXIT
for _ in $(seq 150); do curl -sf -m 3 http://127.0.0.1:18355/ready > /dev/null && ok=1 && break; sleep 2; done
[ "${ok:-}" = 1 ] || { log "lab server not ready: $(tail -2 "$OUT/server.log" | tr '\n' ' ' | cut -c1-300)"; exit 1; }
log "server up, binary $(sha256sum "$BIN" | cut -c1-16), running $(sha256sum /proc/$(nvidia-smi --query-compute-apps=pid --format=csv,noheader | head -1)/exe | cut -c1-16)"
(cd "$TASKS" && find . -type f | sort | xargs -d '\n' sha256sum) > "$OUT/tasks.sha256"
curl -s -m 2 -o /dev/null http://127.0.0.1:4873/react || log "npm registry is not running"
ENGINE_PORT=18355 bash "$S/v2_block.sh" "$OUT" qwen high "$REPS" "$@"
rc=$?; down; sleep 8; trap - EXIT; test "$rc" = 0 || { log "block rc=$rc"; exit "$rc"; }
guard > "$OUT/guard_after.txt" 2>&1 || { log "guard rc=3 after"; exit 3; }
log CALIB_DONE

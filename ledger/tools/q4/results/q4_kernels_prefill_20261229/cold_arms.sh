#!/usr/bin/env bash
# Task bench, step 5: replay arms one after the other on lab servers (port 18355); production must be stopped. Each arm is a new server and a cold cache.
# usage (from $LAB): bash scratch/taskbench/tb_replay.sh <out dir> <set.jsonl> "<name>|<binary>|<draft dir or ->|<NAME=VALUE ...>" ...     e.g. A B B A
set -u
source "$HOME/inkling-lab-v3/env.sh" > /dev/null 2>&1
cd "$LAB" || exit 1
OUT=$1 SET=$2; shift 2; mkdir -p "$OUT"; P=$HOME/qwen4-prod
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$OUT/STATUS"; }
[ "$(systemctl is-active openclaw-qwen38-next.service)" = inactive ] || { log "production is not stopped"; exit 1; }
sed -e 's#^export ASTRAL_REQUEST_LOG=.*#export ASTRAL_REQUEST_LOG="$TB_LOG" ASTRAL_REQUEST_LOG_ROUNDS=1; for kv in $TB_ENV; do export "$kv"; done; [ "$TB_DRAFT" = - ] || D=$TB_DRAFT#' -e 's#--port 18343#--port 18355#' -e 's#^exec "$P/bin/astral" #exec "$TB_BIN" #' "$P/run.sh" > "$OUT/lab_run.sh"
grep -q -- '--port 18355' "$OUT/lab_run.sh" && grep -q TB_LOG "$OUT/lab_run.sh" && grep -q TB_BIN "$OUT/lab_run.sh" || { log "run.sh not as expected"; exit 1; }
SP=; down() { [ -n "$SP" ] && { kill -TERM -- -$SP 2> /dev/null; kill -TERM $SP 2> /dev/null; wait $SP 2> /dev/null; SP=; }; }
trap down EXIT; n=0
for a in "$@"; do
  n=$((n + 1)); IFS='|' read -r name bin draft env <<< "$a"; x=$n.$name
  for _ in $(seq 60); do [ "$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)" -lt 1024 ] && break; sleep 2; done
  guard > "$OUT/$x.guard.txt" 2>&1 || { log "guard rc=3 before $x: STOP"; exit 3; }
  TB_LOG=$OUT/$x.requests.jsonl TB_BIN=$(realpath "$bin") TB_DRAFT=$draft TB_ENV=$env setsid bash "$OUT/lab_run.sh" > "$OUT/$x.server.log" 2>&1 < /dev/null & SP=$!
  ok=; for _ in $(seq 150); do curl -sf -m 3 http://127.0.0.1:18355/ready > /dev/null && ok=1 && break; kill -0 $SP 2> /dev/null || break; sleep 2; done
  [ -n "$ok" ] || { log "$x not ready: $(tail -2 "$OUT/$x.server.log" | tr '\n' ' ' | cut -c1-300)"; exit 1; }
  t=$(date +%s); python3 -IB "$LAB/runs/q4/r29/cold_probe.py" run 18355 3 "$OUT/$x.jsonl"; log "$x rc=$? $(($(date +%s) - t)) s free $(nvidia-smi --query-gpu=memory.free --format=csv,noheader) env [$env]"
  down; sleep 5
done
guard > "$OUT/guard_after.txt" 2>&1 || log "guard rc=3 after"; log REPLAY_DONE

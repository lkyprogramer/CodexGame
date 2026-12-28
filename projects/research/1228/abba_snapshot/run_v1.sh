#!/usr/bin/env bash
# Task bench: blocks of attempts on a lab server (port 18355) with production's binary, run.sh and draft, while production stays stopped (user, 2026-12-25).
# usage (from $LAB): (setsid bash scratch/taskbench/calib.sh <out dir> "<reps>" [task ...] > /dev/null 2>&1 < /dev/null &)     default tasks: tiers A, P (private), B, C
# Waits for the closing benchmark (run 516), whose exit starts production, and stops production again.   BIN=<binary> takes another engine.
set -u
source "$HOME/inkling-lab-v3/env.sh" > /dev/null 2>&1
cd "$LAB" || exit 1
OUT=$1 REPS=$2; shift 2; mkdir -p "$OUT"; P=$HOME/qwen4-prod; PROD=openclaw-qwen38-next.service; BIN=$(realpath "${BIN:-$P/bin/astral}")
B="s02-partial-refund s03-rate-limit s04-order-notify s05-oversell s06-duplicate-callback s07-pay-close-race s08-retry-500 s10-refactor-policy s12-data-migration s13-settlement-query t01-rg-columns t02-marker-cache t04-mtime-reparse t05-query-deadline t06-read-plan-fallback t09-daemon-incidents"
C="s01-payment-module s11-write-tests t03-create-entry-leak t08-query-pool c-read-http c-read-email"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$OUT/STATUS"; }
[ "$(systemctl is-active "$PROD")" = inactive ] || { log "production not stopped"; exit 1; }
for _ in $(seq 60); do [ "$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)" -lt 1024 ] && break; sleep 2; done
[ "$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)" -lt 1024 ] || { log "GPU busy: STOP"; exit 1; }
guard > "$OUT/guard_before.txt" 2>&1 || { log "guard rc=3: STOP"; exit 3; }
[ $# -gt 0 ] || set -- $(cd "$HOME/taskbench/tasks" && ls -d a-* j-*) $B $C
diff -q <(printf '%s\n' "$@" | LC_ALL=C sort) <(LC_ALL=C sort "$TASK_NAMES") >/dev/null || { log "wrong task list"; exit 1; }
sed -e 's#^export ASTRAL_REQUEST_LOG=.*#export ASTRAL_REQUEST_LOG="$TB_LOG" ASTRAL_REQUEST_LOG_ROUNDS=1#' -e 's#--port 18343#--port 18355#' -e 's#^exec "$P/bin/astral" #exec "$TB_BIN" #' "$P/run.sh" > "$OUT/lab_run.sh"
[ "$(diff "$P/run.sh" "$OUT/lab_run.sh" | grep -c '^>')" = 2 ] || [ "$(diff "$P/run.sh" "$OUT/lab_run.sh" | grep -c '^>')" = 3 ] || { log "run.sh not as expected"; exit 1; }
grep -q -- '--port 18355' "$OUT/lab_run.sh" && grep -q TB_LOG "$OUT/lab_run.sh" && grep -q TB_BIN "$OUT/lab_run.sh" || { log "run.sh not as expected"; exit 1; }
TB_LOG=$OUT/requests.jsonl TB_BIN=$BIN setsid bash "$OUT/lab_run.sh" > "$OUT/server.log" 2>&1 < /dev/null & SP=$!
down() { kill -TERM -- -$SP 2>/dev/null; kill -TERM $SP 2>/dev/null; pkill -TERM -P $SP 2>/dev/null; }
trap down EXIT
for _ in $(seq 150); do curl -sf -m 3 http://127.0.0.1:18355/ready > /dev/null && ok=1 && break; sleep 2; done
[ "${ok:-}" = 1 ] || { log "lab server not ready: $(tail -2 "$OUT/server.log" | tr '\n' ' ' | cut -c1-300)"; exit 1; }
log "server up, binary $(sha256sum "$BIN" | cut -c1-16)"
(cd "$HOME/taskbench/tasks" && find . -type f | sort | xargs -d '\n' sha256sum) > "$OUT/tasks.sha256"
curl -s -m 2 -o /dev/null http://127.0.0.1:4873/react || log "npm registry is not running"
ENGINE_PORT=18355 bash "$WINDOW/tb_block.sh" "$OUT" qwen high "$REPS" "$@"
rc=$?; down; sleep 8; trap - EXIT; test "$rc" = 0 || exit "$rc"; guard > "$OUT/guard_after.txt" 2>&1 || { log "guard rc=3 after"; exit 3; }
log "production $(systemctl is-active $PROD)"; log CALIB_DONE

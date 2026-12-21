#!/usr/bin/env bash
# v3.0.490 S4-a stage 1 (user go 2026-12-21: S4 incl. restarts, service not in use): release build of fork C (ASTRAL_Q4_SAMPLE_SEL,
# default off), then production stopped: full selftest, and four lab servers on C with the production run.sh environment
# (port 18355, own request log with round_log) replaying the 102-request Pi set with seed 487000 + i, alternating
# ASTRAL_Q4_SAMPLE_SEL=1 (S1, S2) and =0 (N1, N2). Production is started again at the end. Driver guard around each step.
# usage (from $LAB): (setsid bash scratch/s4/s4a_stage1.sh > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
O="$LAB/scratch/s4"; C=b0399f788fabeb86f0b7863e5d3a666f13039f65; echo $$ > "$O/pid"
R="$LAB/runs/q4/s4a"; mkdir -p "$R"; [ -e "$R/STATUS" ] && { echo "STATUS exists" >&2; exit 1; }
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$R/STATUS"; }
g() { guard > "$R/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
P="$HOME/qwen4-prod"; SET="$LAB/runs/q4/v2s0/replay_set.jsonl"; RP="$LAB/scratch/v2/q4_v2_487_replay.py"
restore() {
  systemctl is-active --quiet openclaw-qwen38-next.service && return
  sudo -n /usr/bin/systemctl start openclaw-qwen38-next.service; log "production start rc=$?"
  for _ in $(seq 60); do curl -s -m 5 -o /dev/null -w '%{http_code}' http://127.0.0.1:18345/v1/models 2>/dev/null | grep -q 200 && break; sleep 5; done
  log "production $(systemctl is-active openclaw-qwen38-next.service) models=$(curl -s -m 5 -o /dev/null -w '%{http_code}' http://127.0.0.1:18345/v1/models) free=$(nvidia-smi --query-gpu=memory.free --format=csv,noheader)"
}
trap 'restore; g end; log S4A_DONE' EXIT
g before
export CARGO_TARGET_DIR="$LAB/build/q4m0-target" ASTRAL_CUDA_ARCHS=89 NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc" CUDA_PATH="$LAB/toolchains/cuda-12.8" PATH="$LAB/toolchains/cuda-12.8/bin:$PATH"
cd "$LAB/src/q4m0" || exit 1
[ "$(git rev-parse HEAD)" = "$C" ] || { log "checkout mismatch"; exit 1; }
nice -n 19 cargo build --release -j 4 -p astral-cli > "$R/build.log" 2>&1; rc=$?
BIN="$LAB/runs/q4/bin/astral-q4-$(echo $C | cut -c1-8)"
[ $rc = 0 ] && cp -p "$CARGO_TARGET_DIR/release/astral" "$BIN" || { log "build rc=$rc: stop"; exit 1; }
log "build ok $(sha256sum "$BIN" | cut -c1-16)"
cd "$LAB" || exit 1
python3 -IB - "$P/run.sh" "$O/lab_run_s4a.sh" <<'PY'
import sys
s = open(sys.argv[1]).read()
a = 'export ASTRAL_REQUEST_LOG="$P/logs/requests.jsonl"'
assert s.count(a) == 1 and s.count('\nexec "$P/bin/astral" serve-qwen4 ') == 1 and s.count('--port 18343') == 1
s = s.replace(a, 'export ASTRAL_REQUEST_LOG="$S4LOG" ASTRAL_REQUEST_LOG_ROUNDS=1')
s = s.replace('\nexec "$P/bin/astral" serve-qwen4 ', '\nexec env ASTRAL_Q4_SAMPLE_SEL="$S4SEL" "$S4BIN" serve-qwen4 ').replace('--port 18343', '--port 18355')
open(sys.argv[2], "w").write(s)
PY
RL="$P/logs/requests.jsonl"
idle=0; for _ in $(seq 40); do idle=$(( $(date +%s) - $(stat -c %Y "$RL") )); [ "$idle" -ge 120 ] && break; sleep 15; done
[ "$idle" -ge 120 ] || { log "production busy (request log idle $idle s): stop"; exit 1; }
sudo -n /usr/bin/systemctl stop openclaw-qwen38-next.service; log "production stop rc=$? (request log idle $idle s)"
sleep 5; log "free after stop $(nvidia-smi --query-gpu=memory.free --format=csv,noheader)"
timeout 1800 nice -n 5 "$BIN" selftest > "$R/selftest.txt" 2>&1; log "selftest rc=$? $(grep -c '"pass": *false' "$R/selftest.txt") false, sel cases $(grep -c 'astral_q4_sel"' "$R/selftest.txt")"
g selftest
up() { for _ in $(seq 120); do curl -s -m 5 -o /dev/null -w '%{http_code}' http://127.0.0.1:18355/v1/models 2>/dev/null | grep -q 200 && return 0; sleep 5; done; return 1; }
stopall() { local p=$1 c; for c in $(cat /proc/$p/task/*/children 2>/dev/null); do stopall "$c"; done; kill -TERM "$p" 2>/dev/null; }
arm() {  # name, ASTRAL_Q4_SAMPLE_SEL
  local n=$1 sel=$2
  (S4LOG="$R/$n"_requests.jsonl S4SEL=$sel S4BIN="$BIN" setsid bash "$O/lab_run_s4a.sh" > "$R/$n"_server.log 2>&1 < /dev/null & echo $! > "$O/$n.pid")
  sleep 2; local bp; bp=$(cat "$O/$n.pid")
  if up; then
    log "$n up (SEL=$sel)"; local t; t=$(date +%s)
    python3 -IB "$RP" run "$SET" http://127.0.0.1:18355 "$R/$n"_replay.jsonl --seed 487000; log "$n replay rc=$? $(( $(date +%s) - t )) s"
  else log "$n not up"; fi
  stopall "$bp"; for _ in $(seq 60); do kill -0 "$bp" 2>/dev/null || break; sleep 1; done; log "$n stopped"; g "$n"
  sleep 5
}
arm S1 1; arm N1 0; arm S2 1; arm N2 0
restore
for n in S1 N1 S2 N2; do python3 -IB "$RP" same "$LAB/runs/q4/s4m/A_replay.jsonl" "$R/$n"_replay.jsonl > "$R/same_A_$n.txt" 2>&1; log "A vs $n $(cat "$R/same_A_$n.txt")"; done
for n in S1 N1 S2 N2; do python3 -IB "$O/q4_s4_rounds.py" "$R/$n"_requests.jsonl > "$R/$n"_rounds.txt 2>&1; done

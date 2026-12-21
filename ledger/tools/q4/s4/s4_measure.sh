#!/usr/bin/env bash
# v3.0.489 S4 step 1 (user go 2026-12-21, production not in use, restart allowed): stop production, then two lab servers on the
# production binary and run.sh environment (port 18355, own request log with round_log), each replaying the 102-request Pi set
# with seed 487000 + i: A plain (per-round wall time), B under nsys --cuda-graph-trace=graph (GPU busy / idle per decode round).
# Then production is started again (frees the VRAM it had grown into). Driver guard before / after each step.
# usage (from $LAB): (setsid bash scratch/s4/s4_measure.sh > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
O="$LAB/scratch/s4"; R="$LAB/runs/q4/s4m"; echo $$ > "$O/pid"
[ -e "$R" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$R"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$R/STATUS"; }
g() { guard > "$R/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
P="$HOME/qwen4-prod"; NS=/usr/local/cuda-12.3/bin/nsys; SET="$LAB/runs/q4/v2s0/replay_set.jsonl"; RP="$LAB/scratch/v2/q4_v2_487_replay.py"
restore() {
  systemctl is-active --quiet openclaw-qwen38-next.service && return
  sudo -n /usr/bin/systemctl start openclaw-qwen38-next.service; log "production start rc=$?"
  for _ in $(seq 60); do curl -s -m 5 -o /dev/null -w '%{http_code}' http://127.0.0.1:18345/v1/models 2>/dev/null | grep -q 200 && break; sleep 5; done
  log "production $(systemctl is-active openclaw-qwen38-next.service) models=$(curl -s -m 5 -o /dev/null -w '%{http_code}' http://127.0.0.1:18345/v1/models) free=$(nvidia-smi --query-gpu=memory.free --format=csv,noheader)"
}
trap 'restore; g end; log S4M_DONE' EXIT
g before
python3 -IB - "$P/run.sh" "$R/rl.sh" <<'PY'
import sys
s = open(sys.argv[1]).read()
i = s.index('\nexec ')
open(sys.argv[2], "w").write(s[:i + 1] + 'echo "$ASTRAL_REQUEST_LOG"\n')
PY
RL=$(bash "$R/rl.sh" 2>/dev/null | tail -1); rm -f "$R/rl.sh"
idle=0; for _ in $(seq 40); do idle=$(( $(date +%s) - $(stat -c %Y "$RL") )); [ "$idle" -ge 120 ] && break; sleep 15; done
[ "$idle" -ge 120 ] || { log "production busy (request log idle $idle s): stop"; exit 1; }
python3 -IB - "$P/run.sh" "$O/lab_run.sh" <<'PY'
import sys
s = open(sys.argv[1]).read()
a = 'export ASTRAL_REQUEST_LOG="$P/logs/requests.jsonl"'
assert s.count(a) == 1 and s.count('\nexec "$P/bin/astral" serve-qwen4 ') == 1 and s.count('--port 18343') == 1
s = s.replace(a, 'export ASTRAL_REQUEST_LOG="$S4LOG" ASTRAL_REQUEST_LOG_ROUNDS=1')
s = s.replace('\nexec "$P/bin/astral" serve-qwen4 ', '\nexec $S4WRAP "$P/bin/astral" serve-qwen4 ').replace('--port 18343', '--port 18355')
open(sys.argv[2], "w").write(s)
PY
sha256sum "$P/bin/astral" | cut -c1-16 > "$R/prod_bin_sha.txt"
sudo -n /usr/bin/systemctl stop openclaw-qwen38-next.service; log "production stop rc=$? (request log idle $idle s)"
sleep 5; log "free after stop $(nvidia-smi --query-gpu=memory.free --format=csv,noheader)"
up() { for _ in $(seq 120); do curl -s -m 5 -o /dev/null -w '%{http_code}' http://127.0.0.1:18355/v1/models 2>/dev/null | grep -q 200 && return 0; sleep 5; done; return 1; }
stopall() {
  local p=$1 c
  for c in $(cat /proc/$p/task/*/children 2>/dev/null); do stopall "$c"; done
  kill -TERM "$p" 2>/dev/null
}
(S4LOG="$R/A_requests.jsonl" S4WRAP="" setsid bash "$O/lab_run.sh" > "$R/A_server.log" 2>&1 < /dev/null & echo $! > "$O/A.pid")
sleep 2; AP=$(cat "$O/A.pid")
if up; then
  log "A up"; t=$(date +%s)
  python3 -IB "$RP" run "$SET" http://127.0.0.1:18355 "$R/A_replay.jsonl" --seed 487000; log "A replay rc=$? $(( $(date +%s) - t )) s"
else log "A not up"; fi
stopall "$AP"; for _ in $(seq 60); do kill -0 "$AP" 2>/dev/null || break; sleep 1; done; log "A stopped"; g A
sleep 5
(S4LOG="$R/B_requests.jsonl" S4WRAP="$NS profile --trace=cuda --cuda-graph-trace=graph --sample=none --cpuctxsw=none --session-new=s4b -o $R/B --force-overwrite true" setsid bash "$O/lab_run.sh" > "$R/B_server.log" 2>&1 < /dev/null & echo $! > "$O/B.pid")
sleep 2; BP=$(cat "$O/B.pid")
if up; then
  log "B up"; t=$(date +%s)
  python3 -IB "$RP" run "$SET" http://127.0.0.1:18355 "$R/B_replay.jsonl" --seed 487000; log "B replay rc=$? $(( $(date +%s) - t )) s"
else log "B not up"; fi
"$NS" stop --session=s4b > "$R/B_nsys_stop.log" 2>&1; log "nsys stop rc=$?"
stopall "$BP"; for _ in $(seq 120); do kill -0 "$BP" 2>/dev/null || break; sleep 1; done; log "B stopped"; g B
restore
ls -la "$R"/B*.nsys-rep >> "$R/STATUS" 2>&1
"$NS" export --type sqlite -o "$R/B.sqlite" -f true "$R/B.nsys-rep" > "$R/B_export.log" 2>&1; log "export rc=$?"
nice -n 10 python3 -IB "$O/q4_s4_gaps.py" "$R/B.sqlite" > "$R/B_gaps.txt" 2>&1; log "gaps rc=$?"
for x in A B; do python3 -IB "$O/q4_s4_rounds.py" "$R/$x"_requests.jsonl > "$R/$x"_rounds.txt 2>&1; done
python3 -IB "$RP" same "$R/A_replay.jsonl" "$R/B_replay.jsonl" > "$R/AB_same.txt" 2>&1; log "A/B $(cat "$R/AB_same.txt")"

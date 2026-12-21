#!/usr/bin/env bash
# v3.0.489 S4 step 1b: the nsys arm again with a fixed capture window (nsys 2023.3 failed to import the full graph-mode trace
# of s4_measure.sh: "wrong event order"). Production stopped again; lab server as in s4_measure.sh (lab_run.sh), the replay
# started once it is up; B1: --cuda-graph-trace=graph, --delay 110 --duration 30; if its export fails, B2: node mode,
# --delay 110 --duration 8. Production is started again at the end.
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
O="$LAB/scratch/s4"; R="$LAB/runs/q4/s4m"; echo $$ > "$O/pid"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$R/STATUS"; }
g() { guard > "$R/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
P="$HOME/qwen4-prod"; NS=/usr/local/cuda-12.3/bin/nsys; SET="$LAB/runs/q4/v2s0/replay_set.jsonl"; RP="$LAB/scratch/v2/q4_v2_487_replay.py"
restore() {
  systemctl is-active --quiet openclaw-qwen38-next.service && return
  sudo -n /usr/bin/systemctl start openclaw-qwen38-next.service; log "production start rc=$?"
  for _ in $(seq 60); do curl -s -m 5 -o /dev/null -w '%{http_code}' http://127.0.0.1:18345/v1/models 2>/dev/null | grep -q 200 && break; sleep 5; done
  log "production $(systemctl is-active openclaw-qwen38-next.service) models=$(curl -s -m 5 -o /dev/null -w '%{http_code}' http://127.0.0.1:18345/v1/models) free=$(nvidia-smi --query-gpu=memory.free --format=csv,noheader)"
}
trap 'restore; g end2; log S4M2_DONE' EXIT
g before2
RL="$P/logs/requests.jsonl"
idle=0; for _ in $(seq 40); do idle=$(( $(date +%s) - $(stat -c %Y "$RL") )); [ "$idle" -ge 120 ] && break; sleep 15; done
[ "$idle" -ge 120 ] || { log "production busy (request log idle $idle s): stop"; exit 1; }
sudo -n /usr/bin/systemctl stop openclaw-qwen38-next.service; log "production stop rc=$? (request log idle $idle s)"
sleep 5
up() { for _ in $(seq 120); do curl -s -m 5 -o /dev/null -w '%{http_code}' http://127.0.0.1:18355/v1/models 2>/dev/null | grep -q 200 && return 0; sleep 5; done; return 1; }
stopall() { local p=$1 c; for c in $(cat /proc/$p/task/*/children 2>/dev/null); do stopall "$c"; done; kill -TERM "$p" 2>/dev/null; }
arm() {  # name, nsys trace options, duration
  local n=$1 opt=$2 dur=$3
  (S4LOG="$R/$n"_requests.jsonl S4WRAP="$NS profile --trace=cuda $opt --sample=none --cpuctxsw=none --delay 110 --duration $dur -o $R/$n --force-overwrite true" setsid bash "$O/lab_run.sh" > "$R/$n"_server.log 2>&1 < /dev/null & echo $! > "$O/$n.pid")
  sleep 2; local bp; bp=$(cat "$O/$n.pid")
  if up; then
    log "$n up"
    (python3 -IB "$RP" run "$SET" http://127.0.0.1:18355 "$R/$n"_replay.jsonl --seed 487000 > /dev/null 2>&1 & echo $! > "$O/$n.rp")
  else log "$n not up"; fi
  for _ in $(seq 400); do kill -0 "$bp" 2>/dev/null || break; sleep 1; done
  kill -0 "$bp" 2>/dev/null && { stopall "$bp"; sleep 20; }
  kill -TERM "$(cat "$O/$n.rp" 2>/dev/null)" 2>/dev/null
  log "$n ended; $(ls "$R/$n".nsys-rep 2>/dev/null | wc -l) report"; g "$n"
  "$NS" export --type sqlite -o "$R/$n.sqlite" -f true "$R/$n.nsys-rep" > "$R/$n"_export.log 2>&1; local rc=$?
  log "$n export rc=$rc"
  return $rc
}
if ! arm B1 "--cuda-graph-trace=graph" 30; then sleep 5; arm B2 "--cuda-graph-trace=node" 8; fi
restore
for n in B1 B2; do [ -s "$R/$n.sqlite" ] && { nice -n 10 python3 -IB "$O/q4_s4_gaps.py" "$R/$n.sqlite" > "$R/$n"_gaps.txt 2>&1; log "$n gaps rc=$?"; }; done

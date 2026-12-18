#!/usr/bin/env bash
# q4_pk_regress.sh (v3.0.433): the Q4-22 park gate (pk_gate.sh: phases ref / test / big on a fresh lab server, port 18344, prod
#   stopped) on a new binary with the v3.0.431 production environment (q4_pk_serve2.sh) and optional extra ASTRAL_* (EXTRA).
#   ref vs test answers must be equal (the interleaved order parks and unparks).
# usage (from $LAB): (EXTRA="ASTRAL_Q4_TOPK5=1" setsid bash scratch/q4_pk_regress.sh <bin> <out dir, absolute> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
cd "$LAB" || exit 1
BIN=$1; O=$2; [ -x "$BIN" ] || exit 1; mkdir -p "$O"; G="$O/gate.log"
log() { echo "$(date +%T) $*" >> "$G"; }
bash pkg/tools/driver_guard.sh check evidence/driver-baseline.txt >> "$G" 2>&1; rc=$?; log "guard before rc=$rc"; [ $rc -eq 3 ] && exit 3
sudo -n /usr/bin/systemctl stop openclaw-qwen38-next.service; log "prod stopped"
sleep 5
serve() {
  local ph=$1; shift
  ( env -i HOME="$HOME" PATH="$PATH" "$@" ASTRAL_REQUEST_LOG="$O/$ph.requests.jsonl" PKBIN="$BIN" PKPORT=18344 setsid sh scratch/q4_pk_serve2.sh > "$O/$ph.serve.log" 2>&1 < /dev/null & echo $! > "$O/$ph.pid" )
  for i in $(seq 1 120); do sleep 5; curl -sf http://127.0.0.1:18344/ready > /dev/null && { log "$ph ready after $((i*5)) s"; return 0; }; done
  log "$ph not ready"; return 1
}
stop() { local p; p=$(cat "$O/$1.pid"); pkill -TERM -s "$p" 2>/dev/null || kill "$p"; for i in $(seq 1 60); do sleep 1; pgrep -s "$p" > /dev/null || break; done; sleep 3; }
for ph in ${PHASES:-ref test big}; do
  serve $ph ${EXTRA:-} || { stop $ph; break; }
  nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -lms 100 > "$O/$ph.mem.txt" 2>/dev/null & M=$!
  timeout 3000 python3 -I scratch/pk_gate.py $ph "$O" runs/t17/inputs/corpus.txt > "$O/$ph.out" 2>&1; log "$ph rc=$?"
  kill $M; stop $ph
done
bash pkg/tools/driver_guard.sh check evidence/driver-baseline.txt >> "$G" 2>&1; rc=$?; log "guard after rc=$rc"
if [ $rc -eq 3 ]; then log "guard failed: production left stopped"; exit 3; fi
sudo -n /usr/bin/systemctl start openclaw-qwen38-next.service; log "prod started ($(systemctl is-active openclaw-qwen38-next.service))"
log done

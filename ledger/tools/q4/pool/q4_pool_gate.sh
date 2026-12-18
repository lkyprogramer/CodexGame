#!/usr/bin/env bash
# Q4-26 GPU gates (v3.0.463), production stopped for the run: driver guard; phases, each on a fresh lab server (hp_serve.sh, port
# 18344) of the new binary with the production switches (host tier, ASTRAL_SCHED=1):
#   ref / test  hp_gate.py ref (PARK 3400) and test (PARK 2000) with the pool on: G1, the parked conversations' switch unchanged
#   off         pool_gate.py A without the pool (the TTFT and answers before Q4-26)
#   A / B       pool_gate.py A and B with ASTRAL_Q4_PREFIX_POOL=8: a start from the pool must answer as the miss did
#   bigoff/big  pool_gate.py big without / with the pool (a ~139K-token prefix, as the Codex App with plugins sent)
# driver guard; production started again (left stopped if the guard fails).
# usage (from $LAB): (PHASES="..." setsid bash scratch/pool/q4_pool_gate.sh <new bin> <out dir, absolute> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
cd "$LAB" || exit 1
NEW=${1:?new bin}; O=${2:?out dir}; mkdir -p "$O"; G="$O/gate.txt"
BASE="ASTRAL_Q4_HOST_PARK=30720 ASTRAL_Q4_DROP_LOAD_CACHE=1 ASTRAL_SCHED=1"; POOL="ASTRAL_Q4_PREFIX_POOL=8"
log() { echo "$(date +%T) $*" >> "$G"; }
bash pkg/tools/driver_guard.sh check evidence/driver-baseline.txt >> "$G" 2>&1; rc=$?; log "guard before rc=$rc"; [ $rc -eq 3 ] && exit 3
sudo -n /usr/bin/systemctl stop openclaw-qwen38-next.service; log "prod stopped ($(systemctl is-active openclaw-qwen38-next.service))"
sleep 5
run() {
  local ph=$1 drv=$2 dp=$3 park=$4; shift 4
  local d="$O/$ph"; mkdir -p "$d"
  bash scratch/hp/hp_serve.sh "$NEW" "$d" "$park" "$@" >> "$G" 2>&1 || { log "$ph serve failed"; bash scratch/hp/hp_stop.sh "$d" >> "$G" 2>&1; return 1; }
  log "$ph serving (PARK $park $*)"
  grep -E "prefix pool" "$d/serve.txt" >> "$G"
  timeout 3600 python3 -I "$drv" "$dp" "$d" runs/t17/inputs/corpus.txt > "$d/driver.txt" 2>&1; log "$ph rc=$?"
  bash scratch/hp/hp_stop.sh "$d" >> "$G" 2>&1; sleep 3
}
H=scratch/hp/hp_gate.py; P=scratch/pool/pool_gate.py
for ph in ${PHASES:-ref test off A B bigoff big}; do
  case $ph in
    ref) run ref $H ref 3400 $BASE $POOL ;;
    test) run test $H test 2000 $BASE $POOL ;;
    off) run off $P A 3400 $BASE ;;
    A) run A $P A 3400 $BASE $POOL ;;
    B) run B $P B 3400 $BASE $POOL ;;
    bigoff) run bigoff $P big 3400 $BASE ;;
    big) run big $P big 3400 $BASE $POOL ;;
    *) log "unknown phase $ph" ;;
  esac
done
bash pkg/tools/driver_guard.sh check evidence/driver-baseline.txt >> "$G" 2>&1; rc=$?; log "guard after rc=$rc"
if [ $rc -eq 3 ]; then log "guard failed: production left stopped"; exit 3; fi
sudo -n /usr/bin/systemctl start openclaw-qwen38-next.service
for i in $(seq 1 60); do sleep 5; curl -sf -m 3 http://127.0.0.1:18343/ready > /dev/null 2>&1 && break; done
log "prod started ($(systemctl is-active openclaw-qwen38-next.service), ready: $(curl -s -m 3 -o /dev/null -w '%{http_code}' http://127.0.0.1:18343/ready))"
log GATE_DONE

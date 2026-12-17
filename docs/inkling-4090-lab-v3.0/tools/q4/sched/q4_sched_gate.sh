#!/usr/bin/env bash
# Q4-25 GPU gates (v3.0.462), production stopped for the run: driver guard; phases, each on a fresh lab server (hp_serve.sh, port
# 18344) of the new binary:
#   ref   hp_gate.py ref,  PARK 3400, ASTRAL_SCHED off
#   test  hp_gate.py test, PARK 2000 + host tier + ASTRAL_SCHED=1 (one request at a time: nothing gives way; G1 against ref)
#   solo  sched_gate.py solo, PARK 3400 + host tier + ASTRAL_SCHED=1: the reference answers and I's TTFT on an idle server
#   fifo  sched_gate.py overlap, B with x-astral-priority: background, ASTRAL_SCHED off: the old order (I waits for B)
#   bg    the same with ASTRAL_SCHED=1: B gives way to I by class
#   cost  overlap without the header, ASTRAL_SCHED=1: both interactive, B gives way by the cost rule
# driver guard; production started again (left stopped if the guard fails).
# usage (from $LAB): (PHASES="..." setsid bash scratch/sched/q4_sched_gate.sh <new bin> <out dir, absolute> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
cd "$LAB" || exit 1
NEW=${1:?new bin}; O=${2:?out dir}; mkdir -p "$O"; G="$O/gate.txt"; HOST="ASTRAL_Q4_HOST_PARK=30720 ASTRAL_Q4_DROP_LOAD_CACHE=1"
log() { echo "$(date +%T) $*" >> "$G"; }
bash pkg/tools/driver_guard.sh check evidence/driver-baseline.txt >> "$G" 2>&1; rc=$?; log "guard before rc=$rc"; [ $rc -eq 3 ] && exit 3
sudo -n /usr/bin/systemctl stop openclaw-qwen38-next.service; log "prod stopped ($(systemctl is-active openclaw-qwen38-next.service))"
sleep 5
run() {
  local ph=$1 drv=$2 dp=$3 park=$4; shift 4
  local d="$O/$ph"; mkdir -p "$d"
  bash scratch/hp/hp_serve.sh "$NEW" "$d" "$park" "$@" >> "$G" 2>&1 || { log "$ph serve failed"; bash scratch/hp/hp_stop.sh "$d" >> "$G" 2>&1; return 1; }
  log "$ph serving (PARK $park $*, HP_BG=${HP_BG:-})"
  timeout 3600 python3 -I "$drv" "$dp" "$d" runs/t17/inputs/corpus.txt > "$d/driver.txt" 2>&1; log "$ph rc=$?"
  bash scratch/hp/hp_stop.sh "$d" >> "$G" 2>&1; sleep 3
}
H=scratch/hp/hp_gate.py; S=scratch/sched/sched_gate.py
for ph in ${PHASES:-ref test solo fifo bg cost}; do
  case $ph in
    ref) run ref $H ref 3400 ;;
    test) run test $H test 2000 $HOST ASTRAL_SCHED=1 ;;
    solo) run solo $S solo 3400 $HOST ASTRAL_SCHED=1 ;;
    fifo) HP_BG=1 run fifo $S overlap 3400 $HOST ;;
    bg) HP_BG=1 run bg $S overlap 3400 $HOST ASTRAL_SCHED=1 ;;
    cost) HP_BG=0 run cost $S overlap 3400 $HOST ASTRAL_SCHED=1 ;;
    *) log "unknown phase $ph" ;;
  esac
done
bash pkg/tools/driver_guard.sh check evidence/driver-baseline.txt >> "$G" 2>&1; rc=$?; log "guard after rc=$rc"
if [ $rc -eq 3 ]; then log "guard failed: production left stopped"; exit 3; fi
sudo -n /usr/bin/systemctl start openclaw-qwen38-next.service
for i in $(seq 1 60); do sleep 5; curl -sf -m 3 http://127.0.0.1:18343/ready > /dev/null 2>&1 && break; done
log "prod started ($(systemctl is-active openclaw-qwen38-next.service), ready: $(curl -s -m 3 -o /dev/null -w '%{http_code}' http://127.0.0.1:18343/ready))"
log GATE_DONE

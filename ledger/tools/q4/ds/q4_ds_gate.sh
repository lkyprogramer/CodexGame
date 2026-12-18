#!/usr/bin/env bash
# v3.0.464 GPU gate (ASTRAL_Q4_DEFAULT_SAMPLING), production stopped for the run: driver guard; five phases, each on a fresh lab
# server (hp_serve.sh, port 18344) with the production switches (host tier, ASTRAL_SCHED=1, ASTRAL_Q4_PREFIX_POOL=12):
#   off   new binary, switch off: ds_gate.py plain
#   old   the deployed binary (astral-q4-af9f7a0e): ds_gate.py plain (off must equal it: G1)
#   on    new binary, ASTRAL_Q4_DEFAULT_SAMPLING=1: ds_gate.py plain (absent fields filled with the release's)
#   exp   the same switch: ds_gate.py explicit (the release's fields sent: must equal on)
#   zero  the same switch: ds_gate.py zero (temperature 0: must equal off's greedy answers)
# driver guard; production started again (left stopped if the guard fails). ds_sum.py compares the phases.
# usage (from $LAB): (setsid bash scratch/ds/q4_ds_gate.sh <new bin> <out dir, absolute> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
cd "$LAB" || exit 1
NEW=${1:?new bin}; O=${2:?out dir}; mkdir -p "$O"; G="$O/gate.txt"
OLD="$LAB/runs/q4/bin/astral-q4-af9f7a0e"
BASE="ASTRAL_Q4_HOST_PARK=30720 ASTRAL_Q4_DROP_LOAD_CACHE=1 ASTRAL_SCHED=1 ASTRAL_Q4_PREFIX_POOL=12"; DS="ASTRAL_Q4_DEFAULT_SAMPLING=1"
log() { echo "$(date +%T) $*" >> "$G"; }
bash pkg/tools/driver_guard.sh check evidence/driver-baseline.txt >> "$G" 2>&1; rc=$?; log "guard before rc=$rc"; [ $rc -eq 3 ] && exit 3
sudo -n /usr/bin/systemctl stop openclaw-qwen38-next.service; log "prod stopped ($(systemctl is-active openclaw-qwen38-next.service))"
sleep 5
run() {
  local ph=$1 bin=$2 seq=$3; shift 3
  local d="$O/$ph"; mkdir -p "$d"
  bash scratch/hp/hp_serve.sh "$bin" "$d" 3400 "$@" >> "$G" 2>&1 || { log "$ph serve failed"; bash scratch/hp/hp_stop.sh "$d" >> "$G" 2>&1; return 1; }
  log "$ph serving ($(basename "$bin"), $*)"
  grep -E "sampling fields" "$d/serve.txt" >> "$G"
  timeout 1200 python3 -I scratch/ds/ds_gate.py "$seq" "$d" > "$d/driver.txt" 2>&1; log "$ph rc=$?"
  bash scratch/hp/hp_stop.sh "$d" >> "$G" 2>&1; sleep 3
}
run off "$NEW" plain $BASE
run old "$OLD" plain $BASE
run on "$NEW" plain $BASE $DS
run exp "$NEW" explicit $BASE $DS
run zero "$NEW" zero $BASE $DS
python3 -IB scratch/ds/ds_sum.py "$O" > "$O/gate_sum.txt" 2>&1
bash pkg/tools/driver_guard.sh check evidence/driver-baseline.txt >> "$G" 2>&1; rc=$?; log "guard after rc=$rc"
if [ $rc -eq 3 ]; then log "guard failed: production left stopped"; exit 3; fi
sudo -n /usr/bin/systemctl start openclaw-qwen38-next.service
for i in $(seq 1 60); do sleep 5; curl -sf -m 3 http://127.0.0.1:18343/ready > /dev/null 2>&1 && break; done
log "prod started ($(systemctl is-active openclaw-qwen38-next.service), ready: $(curl -s -m 3 -o /dev/null -w '%{http_code}' http://127.0.0.1:18343/ready))"
log GATE_DONE

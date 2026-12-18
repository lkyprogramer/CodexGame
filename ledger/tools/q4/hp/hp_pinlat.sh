#!/usr/bin/env bash
# Q4-24 (v3.0.461): hp_pinlat.py with production stopped (driver guard before and after; production started again).
# usage (from $LAB): (setsid bash scratch/hp/hp_pinlat.sh <n> <out file> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
cd "$LAB" || exit 1
N=${1:?n}; O=${2:?out}; G="$O.log"
log() { echo "$(date +%T) $*" >> "$G"; }
bash pkg/tools/driver_guard.sh check evidence/driver-baseline.txt >> "$G" 2>&1; rc=$?; log "guard before rc=$rc"; [ $rc -eq 3 ] && exit 3
sudo -n /usr/bin/systemctl stop openclaw-qwen38-next.service; log "prod stopped ($(systemctl is-active openclaw-qwen38-next.service))"
sleep 5
timeout 900 python3 -I scratch/hp/hp_pinlat.py "$N" "$HOME/inkling-lab-v3/models/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac" > "$O" 2>&1; log "pinlat rc=$?"
bash pkg/tools/driver_guard.sh check evidence/driver-baseline.txt >> "$G" 2>&1; rc=$?; log "guard after rc=$rc"
if [ $rc -eq 3 ]; then log "guard failed: production left stopped"; exit 3; fi
sudo -n /usr/bin/systemctl start openclaw-qwen38-next.service
for i in $(seq 1 60); do sleep 5; curl -sf -m 3 http://127.0.0.1:18343/ready > /dev/null 2>&1 && break; done
log "prod started ($(systemctl is-active openclaw-qwen38-next.service), ready: $(curl -s -m 3 -o /dev/null -w '%{http_code}' http://127.0.0.1:18343/ready))"
log PINLAT_DONE

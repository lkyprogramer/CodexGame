#!/usr/bin/env bash
# Q4-24 GPU gates (v3.0.460), production stopped for the whole run: driver guard; the page-locked test (hp_pin.py, 120 chunks =
# 30 GiB; SKIP_PIN=1 skips it); then phases, each on a fresh lab server (hp_serve.sh, port 18344): ref (new binary, PARK 3400),
# test / test2 (PARK 2000 / 400 + host tier), g2lazy / g2ahead / g2off (PARK 3400: host tier with copies on demotion / host tier
# with copies after each request / no host tier), g2base (old binary), g3new (new + host tier) / g3old (old), pressctl / press
# (PARK 3400 without / with the host tier: 32 conversations of 40K tokens, then new texts and resumed ones); each phase records
# the page cache residency of the model's safetensors (fincore), memory pressure and the server's read bytes (mem_snap.txt);
# driver guard; production started again (left stopped if the guard fails).
# usage (from $LAB): (PHASES="..." setsid bash scratch/hp/q4_hp_gate.sh <new bin> <old bin> <out dir, absolute> > /dev/null 2>&1 < /dev/null &)
set -u
MD=$HOME/inkling-lab-v3/models/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac
GG=$HOME/inkling-lab-v3/models/qwen4/ista-gsq-rco-gguf@44ffdcf
snap() {
  { echo "== $1 $(date +%s)"; fincore -b -n -o RES,SIZE,FILE "$MD"/*.safetensors 2>&1 | sed "s#$HOME/#~/#"; fincore -b -n -o RES "$GG"/*.gguf 2>/dev/null | awk '{s+=$1} END {printf "gguf_res %d\n", s}'; cat /proc/pressure/memory
    grep -E "^(MemFree|MemAvailable|Cached|Shmem):" /proc/meminfo; grep -E "^(pgsteal_kswapd|pgsteal_direct|compact_stall|workingset_refault_file) " /proc/vmstat; [ -n "${3:-}" ] && grep -E "^(read_bytes|rchar):" /proc/$3/io; } >> "$2/mem_snap.txt" 2>&1
}
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
cd "$LAB" || exit 1
NEW=${1:?new bin}; OLD=${2:?old bin}; O=${3:?out dir}; mkdir -p "$O"; G="$O/gate.txt"; HOST="ASTRAL_Q4_HOST_PARK=30720 ASTRAL_Q4_DROP_LOAD_CACHE=1"
log() { echo "$(date +%T) $*" >> "$G"; }
bash pkg/tools/driver_guard.sh check evidence/driver-baseline.txt >> "$G" 2>&1; rc=$?; log "guard before rc=$rc"; [ $rc -eq 3 ] && exit 3
sudo -n /usr/bin/systemctl stop openclaw-qwen38-next.service; log "prod stopped ($(systemctl is-active openclaw-qwen38-next.service))"
sleep 5
[ -n "${SKIP_PIN:-}" ] || { python3 -I scratch/hp/hp_pin.py 120 > "$O/pin.json" 2>&1; log "pin rc=$?"; }
run() {
  local ph=$1 dp=$2 bin=$3 park=$4; shift 4
  local d="$O/$ph"; mkdir -p "$d"
  bash scratch/hp/hp_serve.sh "$bin" "$d" "$park" "$@" >> "$G" 2>&1 || { log "$ph serve failed"; bash scratch/hp/hp_stop.sh "$d" >> "$G" 2>&1; return 1; }
  log "$ph serving ($bin, PARK $park $*)"
  nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -lms 200 > "$d/gpu_mem.txt" 2>/dev/null &
  local M=$!
  local P; P=$(cat "$d/server.pid")
  snap served "$d" "$P"
  ( while [ -d /proc/$P ]; do echo "$(date +%s) $(awk '/VmRSS/{print $2}' /proc/$P/status 2>/dev/null) $(awk '/MemAvailable/{print $2}' /proc/meminfo)"; sleep 1; done ) > "$d/host_mem.txt" 2>/dev/null &
  local H=$!
  timeout 3600 python3 -I scratch/hp/hp_gate.py "$dp" "$d" runs/t17/inputs/corpus.txt > "$d/driver.txt" 2>&1; log "$ph rc=$?"
  snap done "$d" "$P"
  kill $M 2>/dev/null; bash scratch/hp/hp_stop.sh "$d" >> "$G" 2>&1; kill $H 2>/dev/null; sleep 3
}
for ph in ${PHASES:-ref test test2 g2lazy g2ahead g2off g3new g3old pressctl press}; do
  case $ph in
    ref) run ref ref "$NEW" 3400 ;;
    test) run test test "$NEW" 2000 $HOST ;;
    test2) run test2 test2 "$NEW" 400 $HOST ;;
    g2lazy) run g2lazy g2 "$NEW" 3400 $HOST ;;
    g2ahead) run g2ahead g2 "$NEW" 3400 $HOST ASTRAL_Q4_HOST_PARK_AHEAD=1 ;;
    g2off) run g2off g2 "$NEW" 3400 ;;
    g2base) run g2base g2 "$OLD" 3400 ;;
    g3new) run g3new g3 "$NEW" 3400 $HOST ;;
    g3old) run g3old g3 "$OLD" 3400 ;;
    pressctl) HP_SEED=201 run pressctl press "$NEW" 3400 ;;
    press) HP_SEED=101 run press press "$NEW" 3400 $HOST ;;
    press201) HP_SEED=201 run press201 press "$NEW" 3400 $HOST ;;
    *) log "unknown phase $ph" ;;
  esac
done
bash pkg/tools/driver_guard.sh check evidence/driver-baseline.txt >> "$G" 2>&1; rc=$?; log "guard after rc=$rc"
if [ $rc -eq 3 ]; then log "guard failed: production left stopped"; exit 3; fi
sudo -n /usr/bin/systemctl start openclaw-qwen38-next.service
for i in $(seq 1 60); do sleep 5; curl -sf -m 3 http://127.0.0.1:18343/ready > /dev/null 2>&1 && break; done
log "prod started ($(systemctl is-active openclaw-qwen38-next.service), ready: $(curl -s -m 3 -o /dev/null -w '%{http_code}' http://127.0.0.1:18343/ready))"
log GATE_DONE

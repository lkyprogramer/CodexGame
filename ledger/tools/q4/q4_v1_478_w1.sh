#!/usr/bin/env bash
# Ran as scratch/v1/q4_v1w1.sh.
# v3.0.478 V1 window 1 (user go 2026-12-18): six-bit dense multi-row GEMV microbenchmark (scratch/v1/q6bench.cu, no model) and
# ncu of the variants at width 8, production stopped (the GPU to ourselves), restored when the driver guard stayed unchanged.
# usage (from $LAB): (setsid bash scratch/v1/q4_v1w1.sh > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/v1w1"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
P="$HOME/qwen4-prod"; PROD=openclaw-qwen38-next.service; B="$LAB/scratch/v1/q6bench"
cd "$LAB/scratch/v1" || exit 1
python3 -IB - "$P/run.sh" "$Q/rl.sh" <<'PY'
import sys
s = open(sys.argv[1]).read()
i = s.index('\nexec ')
open(sys.argv[2], "w").write(s[:i + 1] + 'echo "$ASTRAL_REQUEST_LOG"\n')
PY
RL=$(bash "$Q/rl.sh" 2>/dev/null | tail -1); rm -f "$Q/rl.sh"
[ -n "$RL" ] && [ -f "$RL" ] || { log "production request log not found"; exit 1; }
log "bench $(sha256sum "$B" | cut -c1-16); prod $(systemctl is-active "$PROD")"
GUARD_BAD=0; STOPPED=0
restore() {
  if [ "$STOPPED" = 1 ] && [ "$GUARD_BAD" = 0 ]; then
    sudo -n /usr/bin/systemctl start "$PROD"; log "prod start rc=$?"; STOPPED=0
    for _ in $(seq 100); do curl -s -m 3 -o /dev/null -w "%{http_code}" http://127.0.0.1:18343/v1/models 2>/dev/null | grep -q 200 && break; sleep 3; done
    log "production $(systemctl is-active "$PROD"); /v1/models $(curl -s -m 5 -o /dev/null -w "%{http_code}" http://127.0.0.1:18343/v1/models)"
  elif [ "$STOPPED" = 1 ]; then log "guard failed: production left stopped"; fi
}
finish() { restore; log "V1W1_DONE"; }
g() { guard > "$Q/guard_$1.txt" 2>&1 || { GUARD_BAD=1; log "guard rc=3 at $1"; exit 3; }; }
trap finish EXIT
g before
for _ in $(seq 30); do
  idle=$(( $(date +%s) - $(stat -c %Y "$RL" 2>/dev/null || echo 0) )); [ "$idle" -ge 120 ] && break; sleep 30
done
[ "$idle" -ge 120 ] || { log "request log busy (idle $idle s): not stopping production"; exit 1; }
log "request log idle ${idle}s"
sudo -n /usr/bin/systemctl stop "$PROD"; log "prod stop rc=$? ($(systemctl is-active "$PROD"))"; STOPPED=1
for i in $(seq 90); do used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1); [ "$used" -lt 1024 ] && break; sleep 2; done
[ "$used" -lt 1024 ] || { log "GPU busy ($used MiB used)"; exit 1; }
timeout 600 nice -n 5 "$B" > "$Q/bench.txt" 2>&1; log "bench rc=$? lines $(wc -l < "$Q/bench.txt")"; g bench
for s in "2048 4096 8" "1025 2048 8" "12288 2048 8" "2048 512 8"; do
  set -- $s
  timeout 600 sudo -n /usr/local/cuda-12.3/bin/ncu --clock-control none --cache-control none --replay-mode application \
    --section SpeedOfLight --section MemoryWorkloadAnalysis --section WarpStateStats --section Occupancy --section LaunchStats --section SchedulerStats \
    --csv --page details -k regex:"q6p|astral_gemv_q6_mma" "$B" ncu "$1" "$2" "$3" > "$Q/ncu_$1_$2_$3.csv" 2> "$Q/ncu_$1_$2_$3.err"
  log "ncu $s rc=$? rows $(wc -l < "$Q/ncu_$1_$2_$3.csv")"; g "ncu_$1_$2"
done
g after

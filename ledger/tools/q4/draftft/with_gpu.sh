#!/usr/bin/env bash
# Runs one command with the GPU to itself: production is stopped once its request log is idle for 120 s and started again at the end (it stays
# stopped if the driver guard fails).
# usage (from $LAB): (setsid bash scratch/draftft/with_gpu.sh <out dir> <command ...> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
R=${1:?}; shift; mkdir -p "$R"; [ -e "$R/STATUS" ] && { echo "STATUS exists" >&2; exit 1; }
cd "$LAB" || exit 1
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$R/STATUS"; }
P="$HOME/qwen4-prod"; PROD=openclaw-qwen38-next.service; RL="$P/logs/requests.jsonl"; STOPPED=0; BAD=0
restore() {
  [ $STOPPED = 1 ] || return
  guard > "$R/guard_end.txt" 2>&1 || { BAD=1; log "guard failed: production left stopped"; return; }
  sudo -n /usr/bin/systemctl start $PROD; log "production start rc=$?"
  for _ in $(seq 72); do curl -sf -m 3 http://127.0.0.1:18345/ready > /dev/null 2>&1 && break; sleep 5; done
  log "production $(systemctl is-active $PROD) ready=$(curl -s -m 3 -o /dev/null -w '%{http_code}' http://127.0.0.1:18345/ready) free=$(nvidia-smi --query-gpu=memory.free --format=csv,noheader)"
}
trap 'restore; log JOB_DONE' EXIT
guard > "$R/guard_before.txt" 2>&1 || { log "guard failed before the start"; exit 3; }
idle=0; for _ in $(seq 40); do idle=$(( $(date +%s) - $(stat -c %Y "$RL") )); [ "$idle" -ge 120 ] && break; sleep 15; done
[ "$idle" -ge 120 ] || { log "production busy (request log idle $idle s): stop"; exit 1; }
sudo -n /usr/bin/systemctl stop $PROD; log "production stop rc=$? (request log idle $idle s)"; STOPPED=1
for _ in $(seq 60); do used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1); [ "$used" -lt 1024 ] && break; sleep 2; done
[ "$used" -lt 1024 ] || { log "GPU busy ($used MiB)"; exit 1; }
t=$(date +%s); "$@" > "$R/out.txt" 2>&1; log "command rc=$? $(( $(date +%s) - t )) s"

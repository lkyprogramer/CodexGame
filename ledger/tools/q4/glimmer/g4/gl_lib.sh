# v3.0.482 G2: helpers for the Glimmer lab server (llama.cpp 3e09b63 + patch_llama.py since v3.0.484, 127.0.0.1:18346); sourced from $LAB
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1; cd "$LAB" || exit 1
GM=$HOME/glimmer/models; GB=$HOME/glimmer/g4/llama-server; PORT=18346; U=openclaw-qwen38-next.service
log() { echo "$(date +%T) $*" | sed "s#$HOME#~#g" >> "$O/run.txt"; }
guard() { bash pkg/tools/driver_guard.sh check evidence/driver-baseline.txt >> "$O/guard.txt" 2>&1; local rc=$?; [ $rc -eq 3 ] && { log "driver guard FAILED"; exit 3; }; return 0; }
prod_stop() { local i idle; for i in $(seq 40); do idle=$(( $(date +%s) - $(stat -c %Y "$HOME/qwen4-prod/logs/requests.jsonl") )); [ "$idle" -ge 120 ] && break; sleep 15; done
  [ "$idle" -ge 120 ] || { log "production busy"; exit 1; }; sudo -n /usr/bin/systemctl stop $U; log "production stopped ($(systemctl is-active $U)), idle $idle s"; }
prod_start() { sudo -n /usr/bin/systemctl start $U; for _ in $(seq 60); do sleep 3; curl -sf -m 3 http://127.0.0.1:18343/ready >/dev/null 2>&1 && break; done; log "production started ($(systemctl is-active $U), ready $(curl -s -m 3 -o /dev/null -w '%{http_code}' http://127.0.0.1:18343/ready))"; }
gl_up() { # <name> [llama-server args ...]
  local n=$1 t0 i; shift; t0=$(date +%s.%N)
  [ "$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)" -lt 1500 ] || { log "GPU in use"; return 1; }
  "$GB" -m $GM/Muse-Glimmer-1.5-30B-UD-Q4_K_XL.gguf -a openclaw/Muse-Glimmer-1.5-30B --host 127.0.0.1 --port $PORT -ngl 999 -fa on -fit off -np 1 --jinja --metrics --temp 1.0 --top-p 0.95 --top-k 64 --min-p 0 "$@" > "$O/serve_$n.txt" 2>&1 < /dev/null &
  GP=$!; echo $GP > "$O/server.pid"
  for i in $(seq 300); do kill -0 $GP 2>/dev/null || { log "$n: server exited: $(tail -3 "$O/serve_$n.txt")"; return 1; }; curl -sf -m 2 http://127.0.0.1:$PORT/health >/dev/null 2>&1 && break; sleep 0.5; done
  log "$n up in $(python3 -c "import time; print(round(time.time()-$t0,1))") s, $(nvidia-smi --query-gpu=memory.used --format=csv,noheader | head -1): $*"; }
gl_down() { kill $GP 2>/dev/null; wait $GP 2>/dev/null; sleep 2; log "down, $(nvidia-smi --query-gpu=memory.used --format=csv,noheader | head -1)"; }
DRAFT="-md $GM/dflash-Muse-Glimmer-1.5-30B-Q4_K_M.gguf -ngld 999 --spec-type draft-dflash2"

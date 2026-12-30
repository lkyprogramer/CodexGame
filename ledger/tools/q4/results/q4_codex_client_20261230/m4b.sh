#!/usr/bin/env bash
# rules_m4b.txt: the deployed files on lab ports (engine 18355, production's gateway program on 18357). Production itself stays stopped.
source "$HOME/inkling-lab-v3/env.sh" > /dev/null 2>&1
cd "$LAB" || exit 1; O=$LAB/runs/q4/conc/m4b; BIN=$LAB/runs/q4/bin/astral-q4-dc564b4b; P=$HOME/qwen4-prod; mkdir "$O" || exit 1
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$O/STATUS"; }
[ "$(cat runs/q4/.gpu-maintenance/owner)" = r29 ] && [ "$(systemctl is-active openclaw-qwen38-next.service)" = inactive ] || { log "not mine, or production runs"; exit 1; }
[ "$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)" -lt 1024 ] || { log "GPU busy"; exit 1; }
guard > "$O/guard0.txt" 2>&1 || { log "guard STOP"; exit 3; }
sed -e "s#^export ASTRAL_REQUEST_LOG=.*#export ASTRAL_REQUEST_LOG=$O/requests.jsonl#" -e 's#--port 18343#--port 18355#' -e "s#^exec \"\$P/bin/astral\" #exec $BIN #" "$P/run.sh" > "$O/run_lab.sh"
[ "$(diff "$P/run.sh" "$O/run_lab.sh" | grep -c '^>')" = 2 ] && grep -q "^exec $BIN " "$O/run_lab.sh" || { log "run.sh not as expected"; exit 1; }
setsid sh "$O/run_lab.sh" > "$O/server.log" 2>&1 < /dev/null & SP=$!
mkdir -p "$O/capture"
python3 -I -B scratch/conc/capture_gw.py serve --listen 18357 --upstream 18355 --dir "$O/capture" --identity "$P/IDENTITY.json" > "$O/gateway.txt" 2>&1 < /dev/null & GW=$!
down() { kill -TERM "$SP" "$GW" 2> /dev/null; for _ in $(seq 60); do kill -0 "$SP" 2> /dev/null || break; sleep 1; done; }
trap down EXIT
ok=; for _ in $(seq 150); do curl -sf -m 3 http://127.0.0.1:18357/ready > /dev/null && ok=1 && break; kill -0 $SP 2> /dev/null || break; sleep 2; done
[ -n "$ok" ] || { log "not up: $(tail -2 "$O/server.log" | tr '\n' ' ' | cut -c1-300)"; exit 1; }
log "up, $(sha256sum "$(readlink -f /proc/$SP/exe)" | cut -c1-16), free $(nvidia-smi --query-gpu=memory.free --format=csv,noheader)"
python3 -IB scratch/conc/http_check2.py 127.0.0.1 18357 > "$O/http.txt" 2>&1; log "http rc $? $(grep -c ^PASS "$O/http.txt") PASS $(grep -c ^FAIL "$O/http.txt") FAIL"
nvidia-smi --query-gpu=memory.free --format=csv,noheader,nounits -lms 500 > "$O/free.txt" 2> /dev/null & MON=$!
python3 -B scratch/conc/m4b.py run "$O" 18357 > "$O/run.txt" 2>&1; log "run rc $? $(tail -1 "$O/run.txt")"
kill $MON 2> /dev/null; sleep 3
python3 -B scratch/conc/m4b.py sum "$O" "$O/capture" > "$O/sum.txt" 2>&1; log "sum rc $? $(tail -1 "$O/sum.txt")"
log "least free $(sort -n "$O/free.txt" | head -1) MiB; panic lines $(grep -ci panic "$O/server.log")"
down; trap - EXIT; sleep 5
guard > "$O/guard1.txt" 2>&1 || { log "guard STOP after"; exit 3; }
log M4B_DONE

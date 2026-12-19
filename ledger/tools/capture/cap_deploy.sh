#!/usr/bin/env bash
# v3.0.481: puts the capture gateway in front of production; goes back on its own if it is not ready or a check fails
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1; cd "$LAB" || exit 1
O=$LAB/runs/q4/cap481d; mkdir -p "$O"; R=$O/deploy.txt; L=$HOME/strata-0.2.3/run-iq3_xxs.sh; P=$HOME/qwen4-prod; G=$P/gateway; U=openclaw-qwen38-next.service
log() { echo "$(date +%T) $*" | sed "s#$HOME#~#g" >> "$R"; }
ready() { for _ in $(seq 60); do sleep 3; curl -sf -m 3 http://127.0.0.1:18343/ready >/dev/null 2>&1 && return 0; done; return 1; }
back() { log "ROLLBACK: $*"; cp -p "$L.pre-gateway-20261219" "$L"; sudo -n /usr/bin/systemctl restart $U; ready && log "rolled back, ready"; log DONE; exit 1; }
mkdir -p "$G"; cp scratch/cap/{capture_gw.py,task.py,start.sh} "$G/"; chmod +x "$G/start.sh"
[ -e "$L.pre-gateway-20261219" ] || cp -p "$L" "$L.pre-gateway-20261219"
for _ in $(seq 30); do idle=$(( $(date +%s) - $(stat -c %Y "$P/logs/requests.jsonl") )); [ "$idle" -ge 120 ] && break; sleep 15; done
[ "$idle" -ge 120 ] || { log "busy, nothing changed"; log DONE; exit 1; }
log "idle $idle s"
bash pkg/tools/driver_guard.sh check evidence/driver-baseline.txt >> "$R" 2>&1; [ $? -eq 3 ] && { log "guard failed"; log DONE; exit 3; }
sed -i 's#^exec \(.*\)/qwen4-prod/run.sh$#exec \1/qwen4-prod/gateway/start.sh \1/qwen4-prod/run.sh#' "$L"
grep -q 'gateway/start.sh' "$L" || { log "launcher not changed"; log DONE; exit 1; }
sudo -n /usr/bin/systemctl restart $U
ready || back "not ready"
log "ready ($(systemctl is-active $U))"
python3 -IB scratch/cap/lat2.py > "$O/lat.txt" 2>&1 || back "latency script failed"
bash scratch/rs/rs_prodchk.sh > "$O/prodchk.txt" 2>&1
grep -q 'answer == nonce: true' "$O/prodchk.txt" || back "client check failed"
M=$(systemctl show -p MainPID --value $U)
GP=$(ps -eo pid,args | awk '/capture_gw.py serve --listen 18343/ && !/awk/ {print $1}' | tail -1); kill -KILL "$GP"; sleep 3
log "gateway killed on purpose: /ready $(curl -s -m 3 -o /dev/null -w '%{http_code}' http://127.0.0.1:18343/ready), engine pid unchanged: $([ "$M" = "$(systemctl show -p MainPID --value $U)" ] && echo true)"
curl -s -m 3 http://127.0.0.1:18343/v1/capture/status >> "$R"; echo >> "$R"
python3 -B "$G/capture_gw.py" check --dir "$HOME/capture" -n 100000 >> "$R" 2>&1
ls -ld "$HOME/capture" | cut -c1-10 >> "$R"; du -sh "$HOME/capture" | cut -f1 >> "$R"
bash pkg/tools/driver_guard.sh check evidence/driver-baseline.txt >> "$R" 2>&1
log DONE

#!/usr/bin/env bash
# v3.0.483 G3: one block of attempts for one arm, then the grades.
# usage: block.sh <qwen|glimmer> <out dir> <item ...>     item = <task>.<thinking>.r<rep>
# qwen: the production engine (18345) behind a second capture gateway on 18344, production stays up. glimmer: production is stopped for the attempts and started before the grades.
ARM=$1; OUT=$2; shift 2; mkdir -p "$OUT/sock" "$OUT/$ARM"; OUT=$(readlink -f "$OUT"); O=$OUT/$ARM/serve.$(date +%m%d%H%M%S); mkdir -p "$O"; G=$HOME/glimmer/g3
source "$HOME/inkling-lab-v3/scratch/gl/gl_lib.sh"; GW=; RL=; SRV=
stop_all() { [ -n "$RL" ] && kill $RL 2>/dev/null; [ -n "$GW" ] && kill $GW 2>/dev/null; if [ "$ARM" = glimmer ]; then [ -n "$SRV" ] && bash scratch/gl/gl_stop.sh "$O" > "$O/stop.txt" 2>&1; sleep 2; prod_start; fi; guard; }
guard; log "block $ARM: $# items"
if [ "$ARM" = glimmer ]; then
  prod_stop; trap stop_all EXIT; for _ in $(seq 60); do [ "$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)" -lt 1500 ] && break; sleep 1; done
  SRV=1; bash scratch/gl/gl_serve.sh x "$O" > "$O/serve.out" 2>&1 || { log "serve failed"; exit 1; }
else
  curl -sf -m 3 http://127.0.0.1:18345/ready > /dev/null || { log "production engine not ready"; exit 1; }; trap stop_all EXIT
  python3 -I -B "$HOME/qwen4-prod/gateway/capture_gw.py" serve --listen 18344 --upstream 18345 --dir "$O/capture" > "$O/gateway.txt" 2>&1 < /dev/null & GW=$!
  for _ in $(seq 40); do curl -sf -m 2 http://127.0.0.1:18344/health > /dev/null && break; sleep 0.25; done
fi
python3 -I $G/bin/relay.py unix "$OUT/sock/s" 18344 > "$O/relay.txt" 2>&1 < /dev/null & RL=$!
for _ in $(seq 40); do [ -S "$OUT/sock/s" ] && break; sleep 0.1; done
for x in "$@"; do
  [ -e "$OUT/$ARM/$x/out.txt" ] && { log "skip $x"; continue; }; t=$(echo "$x" | cut -d. -f1); k=$(echo "$x" | cut -d. -f2); r=$(echo "$x" | cut -d. -f3 | tr -d r)
  if [ "$ARM" = glimmer ] && ! curl -sf -m 5 http://127.0.0.1:18346/health > /dev/null; then
    log "server gone before $x, restarting"; N=$((${N:-0}+1)); [ $N -le 5 ] || { log "too many restarts"; exit 1; }; sleep 3; cp "$O/serve_main.txt" "$O/serve_main.crash$N.txt"; bash scratch/gl/gl_serve.sh x "$O" >> "$O/serve.out" 2>&1 || { log "restart failed"; exit 1; }
  fi
  python3 -I $G/bin/g3.py run $ARM "$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))[sys.argv[2]])' $G/index.json $t)" $r $k "$OUT" >> "$O/run.out" 2>&1; log "$x $(tail -1 "$OUT/runs.jsonl" | python3 -c 'import json,sys; d=json.loads(sys.stdin.read()); print(d["wall"], "rc", d["rc"], d["diff"])')"
  python3 -I $G/bin/effort.py "$O/capture" "$k" > "$O/effort.txt" 2>&1 || { log "WRONG EFFORT: $(cat "$O/effort.txt")"; exit 1; }
done
trap - EXIT; stop_all; log "attempts done, grading"
for x in "$@"; do echo "$OUT/$ARM/$x"; done | xargs -P 3 -I{} python3 -I $G/bin/g3.py grade {} >> "$O/grade.out" 2>&1
log "BLOCK_DONE $ARM"; echo "BLOCK_DONE $ARM $(date +%T)" >> "$OUT/blocks.txt"

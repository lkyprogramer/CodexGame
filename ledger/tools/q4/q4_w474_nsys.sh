#!/usr/bin/env bash
# v3.0.474 (limit-gap plan item 3, step 1): real-concurrency kernel timeline of the deployed decode for the fusion targets:
# nsys (--cuda-graph-trace=node, capture range = qwen4-prof's profiler API) on the production binary and environment for
# decode at doc_8192, verify_3 at doc_8192 and decode at doc_204800; per-kernel step tables (l1_nsys_steps.py) and the
# critical-path attribution (q4_nsys_critical.py). sqlite exports are kept for later analysis.
# Production is restarted on exit unless the driver guard fails; waits for the request log to be idle for 120 s first.
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/w474"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
P="$HOME/qwen4-prod"; F="$P/bin/astral"; PROD=openclaw-qwen38-next.service
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"; OV="$MODELS/qwen4/swift-attn-overlay@b4be5d4"
NS=/usr/local/cuda-12.3/bin/nsys; PY="$LAB/venv/bin/python"; S="$LAB/scratch/w474"
cd "$LAB" || exit 1
python3 -IB - "$P/run.sh" "$Q/prod_env.sh" <<'PY'
import sys
s = open(sys.argv[1]).read()
i = s.index('\nexec ')
open(sys.argv[2], "w").write(s[:i + 1] + 'env | grep -E "^(ASTRAL_|CUDA_MODULE_LOADING=)" | grep -v "^ASTRAL_REQUEST_LOG=" | sort\n')
PY
bash "$Q/prod_env.sh" > "$Q/prod_env.txt" 2>/dev/null; rm -f "$Q/prod_env.sh"
grep -q -i -E "key|secret|token=" "$Q/prod_env.txt" && { log "unexpected variable names in prod_env.txt"; exit 1; }
log "binary $(sha256sum "$F" | cut -c1-16); env $(wc -l < "$Q/prod_env.txt") variables"
for v in $(compgen -v ASTRAL_); do unset "$v"; done
mapfile -t EV < "$Q/prod_env.txt"
cp "$LAB/runs/q4/l0_w1/doc_204800.ids" "$LAB/runs/q4/l0_w1/doc_8192.ids" "$Q/" || exit 1
GUARD_BAD=0
finish() {
  if [ "$GUARD_BAD" = 0 ]; then
    sudo -n /usr/bin/systemctl start "$PROD"; log "prod start rc=$?"
    for i in $(seq 60); do curl -s -m 3 -o /dev/null -w "%{http_code}" http://127.0.0.1:18343/v1/models 2>/dev/null | grep -q 200 && break; sleep 5; done
    log "prod $(systemctl is-active "$PROD"); /v1/models $(curl -s -m 3 -o /dev/null -w "%{http_code}" http://127.0.0.1:18343/v1/models)"
  else log "guard failed: production left stopped"; fi
  log "W474_DONE"
}
g() { guard > "$Q/guard_$1.txt" 2>&1 || { GUARD_BAD=1; log "guard rc=3 at $1"; exit 3; }; }
RL="$P/logs/requests.jsonl"
for i in $(seq 180); do age=$(( $(date +%s) - $(stat -c %Y "$RL") )); [ "$age" -ge 120 ] && break; sleep 10; done
[ "$age" -ge 120 ] || { log "production busy for 30 min (last request ${age}s ago): not stopping"; exit 1; }
g before
trap finish EXIT
log "request log idle ${age}s; stopping production"
sudo -n /usr/bin/systemctl stop "$PROD"; log "prod stop rc=$?"
for i in $(seq 90); do used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1); [ "$used" -lt 1024 ] && break; sleep 2; done
log "GPU after stop: $(nvidia-smi --query-gpu=memory.used,clocks.sm,temperature.gpu,power.draw --format=csv,noheader)"
t0=$(date +%s); ionice -c3 nice -n 19 cat "$M"/*.safetensors "$D"/*.safetensors "$IQ" "$OV"/* > /dev/null 2>&1; log "page cache: read in $(( $(date +%s) - t0 )) s"
for spec in "doc_8192 decode" "doc_8192 verify_3" "doc_204800 decode"; do
  set -- $spec; c=$1; ph=$2; s="T_${c}_$ph"
  env "${EV[@]}" ASTRAL_PROF_PHASES=$ph timeout 1800 "$NS" profile --trace=cuda --cuda-graph-trace=node --sample=none --cpuctxsw=none \
    --capture-range=cudaProfilerApi --capture-range-end=stop -f true -o "$Q/$s" \
    "$F" qwen4-prof "$M" "$Q/${s}_prof" --capacity 206848 --tmax 4096 --decode 64 --verify 3,8 --reps 16 --gap-ms 100 --draft "$D" @"$Q/$c.ids" > "$Q/$s.log" 2>&1
  log "$s rc=$?: $(grep -E '^qwen4-prof: [0-9]+ phases|rror' "$Q/$s.log" | tail -1 | cut -c1-160)"; g "$s"
  "$NS" export --type sqlite -o "$Q/$s.sqlite" -f true "$Q/$s.nsys-rep" > /dev/null 2>&1
  "$PY" -I "$S/l1_nsys_steps.py" "$Q/$s.sqlite" "$Q/$s.json" > "$Q/$s.txt" 2>&1; log "$s steps rc=$?: $(head -1 "$Q/$s.txt" | cut -c1-220)"
  rm -f "$Q/$s.nsys-rep"
done
"$PY" -I "$S/q4_nsys_critical.py" "$Q"/T_*.sqlite > "$Q/critical.json" 2>&1; log "critical rc=$?"
g after

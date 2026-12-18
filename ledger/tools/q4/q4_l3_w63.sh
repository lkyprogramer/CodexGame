#!/usr/bin/env bash
# L3 window 63 (v3.0.452): how much of a deployed decode step is idle between dependent kernels (the most a persistent decode
# kernel could take back), on the v3.0.445 configuration (fork 4fdf4bf, ~/qwen4-prod/run.sh environment). Decode only, at
# doc_8192 and doc_204800: nsys with graph node tracing -> l3_crit.py (compute union without the L2 prefetch kernels, its idle
# intervals, main-stream gaps), plus three runs of the same phase without nsys for the true wall time per token.
# Production stays stopped (user, 2026-12-15: until told to restore); the driver guard runs before and after each run.
# usage (from $LAB): (setsid bash scratch/q4_l3_w63b.sh <package commit> <binary> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/l3_w63"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; F="$LAB/runs/q4/bin/${2:?binary}"; P="$HOME/qwen4-prod"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
OV="$MODELS/qwen4/swift-attn-overlay@b4be5d4"
PROD=openclaw-qwen38-next.service
NS=/usr/local/cuda-12.3/bin/nsys; PY="$LAB/venv/bin/python"
cd "$LAB" || exit 1
[ -x "$F" ] && [ -d "$OV" ] || { log "missing binary or overlay"; exit 1; }
# The production environment: run.sh up to its exec line, then the ASTRAL_* variables it exported.
python3 -IB - "$P/run.sh" "$Q/prod_env.sh" <<'PY'
import sys
s = open(sys.argv[1]).read()
i = s.index('\nexec ')
open(sys.argv[2], "w").write(s[:i + 1] + 'env | grep -E "^(ASTRAL_|CUDA_MODULE_LOADING=)" | grep -v "^ASTRAL_REQUEST_LOG=" | sort\n')
PY
bash "$Q/prod_env.sh" > "$Q/prod_env.txt" 2>/dev/null; rm -f "$Q/prod_env.sh"
grep -q -i -E "key|secret|token=" "$Q/prod_env.txt" && { log "unexpected variable names in prod_env.txt"; exit 1; }
n=$(wc -l < "$Q/prod_env.txt"); grep -q "^ASTRAL_Q4_BF16_TC_MIN=2$" "$Q/prod_env.txt" && grep -q "^ASTRAL_Q4_HC_MIX_TC=2$" "$Q/prod_env.txt" || { log "prod env lacks BF16_TC_MIN / HC_MIX_TC"; exit 1; }
log "package $PC; F $(sha256sum "$F" | cut -c1-16); prod $(sha256sum "$P/bin/astral" | cut -c1-16); env $n variables"
for v in $(compgen -v ASTRAL_); do unset "$v"; done
mapfile -t EV < "$Q/prod_env.txt"
GUARD_BAD=0
finish() {
  if [ "$GUARD_BAD" = 0 ]; then log "production left stopped ($(systemctl is-active "$PROD"))"
  else log "guard failed: production left stopped"; fi
}
g() { guard > "$Q/guard_$1.txt" 2>&1 || { GUARD_BAD=1; log "guard rc=3 at $1"; exit 3; }; }
busy() { local used; used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1); [ "$used" -ge 1024 ] && { log "$1 rc=98: GPU busy ($used MiB used)"; return 0; }; return 1; }
cp "$LAB/runs/q4/l0_w1/doc_204800.ids" "$LAB/runs/q4/l0_w1/doc_8192.ids" "$LAB/scratch/l1_nsys_steps.py" "$Q/" || exit 1
g before
trap finish EXIT
sudo -n /usr/bin/systemctl stop "$PROD"; log "prod stop rc=$?"
for i in $(seq 90); do used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1); [ "$used" -lt 1024 ] && break; sleep 2; done
log "GPU after stop: $(nvidia-smi --query-gpu=memory.used,clocks.sm,temperature.gpu,power.draw --format=csv,noheader)"
cp "$LAB/scratch/l3_crit.py" "$Q/" || exit 1
t0=$(date +%s); ionice -c3 nice -n 19 cat "$M"/*.safetensors "$D"/*.safetensors "$IQ" "$OV"/* > /dev/null 2>&1; log "page cache: read in $(( $(date +%s) - t0 )) s"
for c in doc_8192 doc_204800; do
  s="T_${c}_decode"; busy "$s" && continue
  env "${EV[@]}" ASTRAL_PROF_PHASES=decode timeout 1800 "$NS" profile --trace=cuda --cuda-graph-trace=node --sample=none --cpuctxsw=none \
    --capture-range=cudaProfilerApi --capture-range-end=stop -f true -o "$Q/$s" \
    "$F" qwen4-prof "$M" "$Q/${s}_prof" --capacity 206848 --tmax 4096 --decode 64 --verify 4,8 --reps 2 --gap-ms 100 --draft "$D" @"$Q/$c.ids" > "$Q/$s.log" 2>&1
  log "$s rc=$?: $(grep -E '^qwen4-prof: [0-9]+ phases|rror' "$Q/$s.log" | tail -1 | cut -c1-160)"; g "$s"
  "$NS" export --type sqlite -o "$Q/$s.sqlite" -f true "$Q/$s.nsys-rep" > /dev/null 2>&1
  "$PY" -I "$Q/l3_crit.py" "$Q/$s.sqlite" "$Q/$s.json" > "$Q/$s.txt" 2>&1; log "$s crit rc=$?: $(head -c 300 "$Q/$s.txt")"
  "$PY" -I "$Q/l1_nsys_steps.py" "$Q/$s.sqlite" "$Q/${s}_steps.json" > "$Q/${s}_steps.txt" 2>&1
  rm -f "$Q/$s.sqlite" "$Q/$s.nsys-rep"
  for r in 1 2 3; do
    w="W_${c}_r$r"; busy "$w" && continue
    env "${EV[@]}" timeout 1800 "$F" qwen4-prof "$M" "$Q/${w}_prof" --capacity 206848 --tmax 4096 --decode 64 --verify 4,8 --reps 2 --gap-ms 100 --draft "$D" @"$Q/$c.ids" > "$Q/$w.log" 2>&1
    log "$w rc=$?: decode $(python3 -IB -c 'import json,sys; p=[x for x in json.load(open(sys.argv[1]))["phases"] if x["name"]=="decode"][0]; print("%.4f ms/token" % (p["wall_ms"]/p["launches"]))' "$Q/${w}_prof.json" 2>&1)"; g "$w"
  done
done
g after
log "L3_W63_DONE"

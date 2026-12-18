#!/usr/bin/env bash
# L4 ncu12 (v3.0.447, exploration only, no verdict): ncu of the six-bit dense GEMVs on the deployed configuration of v3.0.445
# (fork 4fdf4bf, ~/qwen4-prof environment from run.sh) at doc_8192: astral_gemv_q6_mma in verify_8 (the 12288-, 2048-, 1040- and
# 9856-row launches) and the 1-token astral_gemv_q6 in plain decode, for registers, occupancy, throughput and stall reasons
# (window 55: the tensor-core form runs at 50-60% of the 1-token GEMV's speed on the same bytes).
# Production stays stopped (user, 2026-12-15: until told to restore); the driver guard runs before and after each run.
# usage (from $LAB): (setsid bash scratch/q4_l4_ncu12.sh <package commit> <binary> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/l4_ncu12"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; F="$LAB/runs/q4/bin/${2:?binary}"; P="$HOME/qwen4-prod"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
OV="$MODELS/qwen4/swift-attn-overlay@b4be5d4"
PROD=openclaw-qwen38-next.service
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
cp "$LAB/runs/q4/l0_w1/doc_8192.ids" "$Q/" || exit 1
g before
trap finish EXIT
sudo -n /usr/bin/systemctl stop "$PROD"; log "prod stop rc=$?"
for i in $(seq 90); do used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1); [ "$used" -lt 1024 ] && break; sleep 2; done
log "GPU after stop: $(nvidia-smi --query-gpu=memory.used,clocks.sm,temperature.gpu,power.draw --format=csv,noheader)"
t0=$(date +%s); ionice -c3 nice -n 19 cat "$M"/*.safetensors "$D"/*.safetensors "$IQ" "$OV"/* > /dev/null 2>&1; log "page cache: read in $(( $(date +%s) - t0 )) s"
NC=/usr/local/cuda-12.3/bin/ncu
SECT="--section SpeedOfLight --section WarpStateStats --section Occupancy --section SchedulerStats --section MemoryWorkloadAnalysis --section LaunchStats --section InstructionStats"
for k in V D; do
  s="N_$k"; busy "$s" && continue
  if [ $k = V ]; then ph=verify_8; re="regex:astral_gemv_q6_mma"; else ph=decode; re="regex:^astral_gemv_q6$"; fi
  sudo -n "$NC" --clock-control none --cache-control none $SECT -f -o "$Q/$s" -k "$re" --launch-skip 100 --launch-count 40 \
    env "${EV[@]}" ASTRAL_PROF_PHASES=$ph timeout 3600 "$F" qwen4-prof "$M" "$Q/${s}_prof" --capacity 16384 --tmax 4096 --decode 8 --verify 8 --reps 2 --gap-ms 10 --draft "$D" @"$Q/doc_8192.ids" > "$Q/$s.log" 2>&1
  log "$s ncu rc=$?: $(grep -E '^qwen4-prof: [0-9]+ phases|==ERROR==|rror' "$Q/$s.log" | tail -2 | cut -c1-200 | tr '\n' ' ')"; g "$s"
  "$NC" --import "$Q/$s.ncu-rep" --page details --print-details all > "$Q/details_$k.txt" 2>&1
  rm -f "$Q/$s.ncu-rep"
done
g after
log "L4_NCU12_DONE"

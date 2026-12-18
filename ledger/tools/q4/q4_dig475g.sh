#!/usr/bin/env bash
# v3.0.475 deep dig, session 6 (production stays stopped: user authorization 2026-12-18). ASTRAL_Q4_ARGMAX_MB=1 (existing, selftested,
# the same greedy choice; never reached the production env after the P14 gate failed in v3.0.345) against the production env:
#   arms P (production env) and A (P + ASTRAL_Q4_ARGMAX_MB=1), one discarded warm-up run, then 3 interleaved runs each, qwen4-spec after
#   8,192 tokens, plus one pair after 131,072 tokens
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/dig475g"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"; chmod 777 "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
P="$HOME/qwen4-prod"; F="$P/bin/astral"; PROD=openclaw-qwen38-next.service
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
A="$MODELS/qwen4/ninfer-gsq-iq3s"; W=Qwen4-35B-A3B-GSQ-RCO-IQ3_S-ninfer-v3.ninfer; T=Qwen4-35B-A3B-ngram-table-IQ4_NL-ninfer-v3.ninfer
IMG=ninfer-all:diag472; NSD=/opt/nvidia/nsight-systems/2023.3.3; NAME=unused-dig475g; PORT=18999
cd "$LAB" || exit 1
for v in $(compgen -v ASTRAL_); do unset "$v"; done
cp "$LAB/runs/q4/dig475b/prod_env.txt" "$LAB/runs/q4/dig475b/req_8192.json" "$LAB/runs/q4/dig475c/doc_8192.ids" "$LAB/runs/q4/dig475c/doc_131072.ids" "$Q/" || exit 1
mapfile -t EV < "$Q/prod_env.txt"
log "binary $(sha256sum "$F" | cut -c1-16); env $(wc -l < "$Q/prod_env.txt") variables; prod $(systemctl is-active "$PROD")"
GUARD_BAD=0
finish() { docker stop -t 30 "$NAME" > /dev/null 2>&1; docker rm -f "$NAME" > /dev/null 2>&1; log "production left stopped ($(systemctl is-active "$PROD")), guard_bad=$GUARD_BAD"; log "DIG475G_DONE"; }
g() { guard > "$Q/guard_$1.txt" 2>&1 || { GUARD_BAD=1; log "guard rc=3 at $1"; exit 3; }; }
systemctl is-active --quiet "$PROD" && { log "production is running: not part of this session"; exit 1; }
g before
trap finish EXIT
for i in $(seq 90); do used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1); [ "$used" -lt 1024 ] && break; sleep 2; done
log "GPU: $(nvidia-smi --query-gpu=memory.used,clocks.sm,temperature.gpu,power.draw --format=csv,noheader)"
t0=$(date +%s); ionice -c3 nice -n 19 cat "$M"/*.safetensors "$D"/*.safetensors > /dev/null 2>&1; log "page cache: read in $(( $(date +%s) - t0 )) s"
nvidia-smi --query-gpu=timestamp,pstate,clocks.sm,clocks.mem,power.draw,temperature.gpu,utilization.gpu --format=csv,noheader -lms 100 > "$Q/smi.csv" 2>/dev/null &
SMI=$!
run() { local s=$1 n=$2; shift 2
  echo "$(date -u +%FT%T.%3NZ) start $s" >> "$Q/marks.txt"
  env "${EV[@]}" "$@" timeout 1800 "$F" qwen4-spec "$M" "$D" "$Q/$s" --n 256 --capacity 206848 --tmax 4096 @"$Q/doc_$n.ids" > "$Q/$s.log" 2>&1
  rc=$?; echo "$(date -u +%FT%T.%3NZ) end $s" >> "$Q/marks.txt"
  log "$s rc=$rc: $(python3 -IB "$LAB/scratch/dig/parseE.py" "$Q" "$s" 2>&1 | tail -1) $(grep -m1 -o 'error:.*' "$Q/$s.log" | cut -c1-160)"; g "$s"; }
run W_warm 8192
for r in 1 2 3; do run E_P_r$r 8192; run E_A_r$r 8192 ASTRAL_Q4_ARGMAX_MB=1; done
run L_P_r1 131072; run L_A_r1 131072 ASTRAL_Q4_ARGMAX_MB=1
kill $SMI 2>/dev/null
g after

#!/usr/bin/env bash
# v3.0.475 deep dig, session 5 (production stays stopped: user authorization 2026-12-18). nsys with graph-level tracing (one record per
# graph launch, low overhead) on our production binary/env, qwen4-spec after 8,192 tokens, to measure each plain step's GPU time inside
# the decode graph against the step period (the host round trip between steps: token upload, argmax, synchronize, copy back).
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/dig475f"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
P="$HOME/qwen4-prod"; F="$P/bin/astral"; PROD=openclaw-qwen38-next.service
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
NSYS=/usr/local/cuda-12.3/bin/nsys
cd "$LAB" || exit 1
for v in $(compgen -v ASTRAL_); do unset "$v"; done
cp "$LAB/runs/q4/dig475b/prod_env.txt" "$LAB/runs/q4/dig475c/doc_8192.ids" "$Q/" || exit 1
mapfile -t EV < "$Q/prod_env.txt"
GUARD_BAD=0
finish() { log "production left stopped ($(systemctl is-active "$PROD")), guard_bad=$GUARD_BAD"; log "DIG475F_DONE"; }
g() { guard > "$Q/guard_$1.txt" 2>&1 || { GUARD_BAD=1; log "guard rc=3 at $1"; exit 3; }; }
systemctl is-active --quiet "$PROD" && { log "production is running: not part of this session"; exit 1; }
g before
trap finish EXIT
ionice -c3 nice -n 19 cat "$M"/*.safetensors "$D"/*.safetensors > /dev/null 2>&1
for r in 1 2; do
  s=G_r$r
  "$NSYS" profile --trace=cuda --cuda-graph-trace=graph --sample=none --cpuctxsw=none -f true -o "$Q/$s" \
    env "${EV[@]}" "$F" qwen4-spec "$M" "$D" "$Q/$s" --n 256 --capacity 206848 --tmax 4096 @"$Q/doc_8192.ids" > "$Q/$s.log" 2>&1
  rc=$?; log "$s rc=$rc: $(python3 -IB "$LAB/scratch/dig/parseE.py" "$Q" "$s" 2>&1 | tail -1)"; g "$s"
  nice "$NSYS" export --type sqlite -o "$Q/$s.sqlite" -f true "$Q/$s.nsys-rep" > /dev/null 2>&1; log "$s sqlite $(stat -c %s "$Q/$s.sqlite" 2>/dev/null)"
done

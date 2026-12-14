#!/usr/bin/env bash
# L4 window 33 (v3.0.434): L0c, the same-card external anchor. NInfer (image ghcr.io/iamwavecut/ninfer-all:cuda12.9, ninfer_bench
# 2026-12-04.2+e626020, pulled 2026-12-04 for XM-02 and never run) on its own Qwen4-35B-A3B artifact (UD-Q4_K_M, ninfer-v3, 11.8 GB),
# plain (no speculation), KV fp8 like ours: prefill at 4096 / 32768 and decode after 8192 and 204800 tokens of our doc corpus.
# The container runs with --rm and only reads the model and corpus (mounted read-only); the image is not changed.
# Production is stopped for the window and started at the end; the driver guard runs before and after each run.
# usage (from $LAB): (setsid bash scratch/q4_l4_w33.sh <package commit> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/l4_w33"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; IMG=ghcr.io/iamwavecut/ninfer-all:cuda12.9
A="$MODELS/qwen4/ninfer-v3"; W=Qwen4-35B-A3B-UD-Q4_K_M-ninfer-v3.ninfer
PROD=openclaw-qwen38-next.service
cd "$LAB" || exit 1
[ -f "$A/$W" ] || { log "missing artifact"; exit 1; }
cp "$LAB/runs/q4/l0_w1/doc_204800.ids" "$Q/corpus.ids" || exit 1
log "package $PC; image $(docker image inspect $IMG --format '{{.Id}}' | cut -c1-19); artifact $(stat -c %s "$A/$W") B"
GUARD_BAD=0
finish() {
  if [ "$GUARD_BAD" = 0 ]; then sudo -n /usr/bin/systemctl start "$PROD"; log "prod start rc=$? ($(systemctl is-active "$PROD"))"
  else log "guard failed: production left stopped"; fi
}
g() { guard > "$Q/guard_$1.txt" 2>&1 || { GUARD_BAD=1; log "guard rc=3 at $1"; exit 3; }; }
g before
trap finish EXIT
sudo -n /usr/bin/systemctl stop "$PROD"; log "prod stop rc=$?"
for i in $(seq 90); do used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1); [ "$used" -lt 1024 ] && break; sleep 2; done
log "GPU after stop: $(nvidia-smi --query-gpu=memory.used,clocks.sm,temperature.gpu,power.draw --format=csv,noheader)"
t0=$(date +%s); ionice -c3 nice -n 19 cat "$A/$W" > /dev/null 2>&1; log "page cache: read in $(( $(date +%s) - t0 )) s"
bench() {  # name, then ninfer_bench options
  local s=$1; shift
  ( while :; do nvidia-smi --query-gpu=memory.used,clocks.sm,power.draw --format=csv,noheader,nounits; sleep 1; done ) > "$Q/$s.smi" 2>/dev/null & local sp=$!
  timeout 2400 docker run --rm --gpus all --network none -v "$A:/m:ro" -v "$Q:/q:ro" --entrypoint /opt/ninfer/multi/ninfer_bench $IMG \
    --weights /m/$W --corpus /q/corpus.ids --kv-dtype fp8 -o json "$@" > "$Q/$s.json" 2> "$Q/$s.err"
  local rc=$?; kill $sp 2>/dev/null
  log "$s rc=$rc: $(tail -2 "$Q/$s.err" | tr '\n' ' ' | cut -c1-200); peak MiB $(cut -d, -f1 "$Q/$s.smi" | sort -n | tail -1)"; g "$s"
}
bench N_pp -p 4096,32768 -r 3 --warmup 1
bench N_tg8k -pg "8192,128" -r 3 --warmup 1
bench N_tg200k -pg "204800,128" -r 2 --warmup 1 --max-ctx 206848
bench N_pp_fast -p 32768 -r 3 --warmup 1 --fast-prefill-kernel
g after
log "L4_W33_DONE"

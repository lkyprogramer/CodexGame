#!/usr/bin/env bash
# v3.0.472 diagnostic round (limit-gap plan item 2), one production stop:
#   S  our serving-path plain decode (qwen4-spec, GPU argmax) after 8,192 / 32,768 / 131,072 tokens of doc_204800, 2 runs each
#   N  NInfer (image ninfer-all:diag472 = ghcr.io/iamwavecut/ninfer-all@sha256:f2265ec0..., dd1533c) GSQ-RCO IQ3_S artifact,
#      plain decode after the same prompt lengths (ninfer_bench -pg P,128, KV fp8), read-only mounts, --network none
#   K  ncu per-kernel duration and DRAM bytes, every launch of a short qwen4-prof run at doc_8192 (decode 8 steps; verify_3),
#      the last steps are read off in launch order (sudo -n ncu, --clock-control none --cache-control none, graph nodes;
#      the fork has no cudaProfilerStart, so no capture range; 200K per-kernel timing comes from W61 nsys)
# Production is restarted on exit unless the driver guard fails. Waits for the request log to be idle for 120 s first.
# usage (from $LAB): (setsid bash scratch/diag472/q4_diag472.sh > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/diag472"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
P="$HOME/qwen4-prod"; F="$P/bin/astral"; PROD=openclaw-qwen38-next.service
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"; OV="$MODELS/qwen4/swift-attn-overlay@b4be5d4"
A="$MODELS/qwen4/ninfer-gsq-iq3s"; W=Qwen4-35B-A3B-GSQ-RCO-IQ3_S-ninfer-v3.ninfer; T=Qwen4-35B-A3B-ngram-table-IQ4_NL-ninfer-v3.ninfer
IMG=ninfer-all:diag472; NCU=/usr/local/cuda-12.3/bin/ncu
cd "$LAB" || exit 1
python3 -IB - "$P/run.sh" "$Q/prod_env.sh" <<'PY'
import sys
s = open(sys.argv[1]).read()
i = s.index('\nexec ')
open(sys.argv[2], "w").write(s[:i + 1] + 'env | grep -E "^(ASTRAL_|CUDA_MODULE_LOADING=)" | grep -v "^ASTRAL_REQUEST_LOG=" | sort\n')
PY
bash "$Q/prod_env.sh" > "$Q/prod_env.txt" 2>/dev/null; rm -f "$Q/prod_env.sh"
grep -q -i -E "key|secret|token=" "$Q/prod_env.txt" && { log "unexpected variable names in prod_env.txt"; exit 1; }
log "binary $(sha256sum "$F" | cut -c1-16); env $(wc -l < "$Q/prod_env.txt") variables; image $(docker image inspect $IMG --format '{{.Id}}' | cut -c1-19)"
for v in $(compgen -v ASTRAL_); do unset "$v"; done
mapfile -t EV < "$Q/prod_env.txt"
python3 -IB - "$LAB/runs/q4/l0_w1/doc_204800.ids" "$Q" <<'PY'
import sys
t = open(sys.argv[1]).read().split()
for n in (8192, 32768, 131072):
    open("%s/doc_%d.ids" % (sys.argv[2], n), "w").write(" ".join(t[:n]) + "\n")
open(sys.argv[2] + "/corpus.ids", "w").write(" ".join(t) + "\n")
PY
cp "$LAB/runs/q4/l0_w1/doc_204800.ids" "$Q/doc_204800.ids"
GUARD_BAD=0
finish() {
  if [ "$GUARD_BAD" = 0 ]; then
    sudo -n /usr/bin/systemctl start "$PROD"; log "prod start rc=$?"
    for i in $(seq 60); do curl -s -m 3 -o /dev/null -w "%{http_code}" http://127.0.0.1:18343/v1/models 2>/dev/null | grep -q 200 && break; sleep 5; done
    log "prod $(systemctl is-active "$PROD"); /v1/models $(curl -s -m 3 -o /dev/null -w "%{http_code}" http://127.0.0.1:18343/v1/models)"
  else log "guard failed: production left stopped"; fi
  log "DIAG472_DONE"
}
g() { guard > "$Q/guard_$1.txt" 2>&1 || { GUARD_BAD=1; log "guard rc=3 at $1"; exit 3; }; }
smi() { ( while :; do nvidia-smi --query-gpu=memory.used,clocks.sm,clocks.mem,power.draw --format=csv,noheader,nounits; sleep 1; done ) > "$Q/$1.smi" 2>/dev/null & SP=$!; }
RL="$P/logs/requests.jsonl"
for i in $(seq 180); do age=$(( $(date +%s) - $(stat -c %Y "$RL") )); [ "$age" -ge 120 ] && break; sleep 10; done
[ "$age" -ge 120 ] || { log "production busy for 30 min (last request ${age}s ago): not stopping"; exit 1; }
g before
trap finish EXIT
log "request log idle ${age}s; stopping production"
sudo -n /usr/bin/systemctl stop "$PROD"; log "prod stop rc=$?"
for i in $(seq 90); do used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1); [ "$used" -lt 1024 ] && break; sleep 2; done
log "GPU after stop: $(nvidia-smi --query-gpu=memory.used,clocks.sm,temperature.gpu,power.draw,power.limit --format=csv,noheader)"
t0=$(date +%s); ionice -c3 nice -n 19 cat "$M"/*.safetensors "$D"/*.safetensors "$IQ" "$OV"/* "$A/$W" "$A/$T" > /dev/null 2>&1; log "page cache: read in $(( $(date +%s) - t0 )) s"
for n in 8192 32768 131072; do for r in 1 2; do
  s="S_${n}_r$r"; smi "$s"
  env "${EV[@]}" timeout 1800 "$F" qwen4-spec "$M" "$D" "$Q/$s" --n 256 --capacity 206848 --tmax 4096 @"$Q/doc_$n.ids" > "$Q/$s.log" 2>&1
  rc=$?; kill $SP 2>/dev/null
  log "$s rc=$rc: $(python3 -IB -c 'import json,sys; p=json.load(open(sys.argv[1]))["plain"]; print("plain decode %.4f ms/token over %d steps" % (p["decode_ms"]/p["steps"], p["steps"]))' "$Q/$s.json" 2>&1 | tail -1)"; g "$s"
done; done
bench() {
  local s=$1; shift; smi "$s"
  timeout 2400 docker run --rm --gpus all --network none -v "$A:/m:ro" -v "$Q:/q:ro" --entrypoint /opt/ninfer/multi/ninfer_bench $IMG \
    --weights /m/$W --corpus /q/corpus.ids --kv-dtype fp8 -o json "$@" > "$Q/$s.json" 2> "$Q/$s.err"
  local rc=$?; kill $SP 2>/dev/null
  log "$s rc=$rc: $(tail -2 "$Q/$s.err" | tr '\n' ' ' | cut -c1-240); peak MiB $(cut -d, -f1 "$Q/$s.smi" | sort -n | tail -1)"; g "$s"
  return $rc
}
TB="--ngram-table /m/$T"
bench N_probe -n 16 -r 1 --warmup 0 $TB || { log "ngram-table option rejected or failed; running without it"; TB=""; bench N_probe2 -n 16 -r 1 --warmup 0; }
bench N_8192 -pg "8192,128" -r 3 --warmup 1 $TB
bench N_32768 -pg "32768,128" -r 3 --warmup 1 $TB
bench N_131072 -pg "131072,128" -r 2 --warmup 1 --max-ctx 133120 $TB
for spec in "doc_8192 decode" "doc_8192 verify_3"; do
  set -- $spec; c=$1; ph=$2; s="K_${c}_${ph}"
  timeout 3600 sudo -n "$NCU" --clock-control none --cache-control none --graph-profiling node \
    --launch-count 20000 --metrics gpu__time_duration.sum,dram__bytes_read.sum,dram__bytes_write.sum,lts__t_sector_hit_rate.pct \
    -f -o "$Q/$s" env "${EV[@]}" ASTRAL_PROF_PHASES=$ph "$F" qwen4-prof "$M" "$Q/${s}_prof" --capacity 206848 --tmax 4096 --decode 8 --verify 3 --reps 1 --gap-ms 100 --draft "$D" @"$Q/$c.ids" > "$Q/$s.log" 2>&1
  log "$s rc=$?: $(grep -E '==PROF==|==ERROR==|rror' "$Q/$s.log" | tail -2 | tr '\n' ' ' | cut -c1-240)"; g "$s"
  "$NCU" --import "$Q/$s.ncu-rep" --csv --page raw --metrics gpu__time_duration.sum,dram__bytes_read.sum,dram__bytes_write.sum,lts__t_sector_hit_rate.pct > "$Q/$s.csv" 2>"$Q/$s.csv.err"
  log "$s csv rows $(wc -l < "$Q/$s.csv")"
done
g after

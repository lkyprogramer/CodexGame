#!/usr/bin/env bash
# v3.0.475 deep dig, session 1 (rerun: 4 decode steps, eager draft-head kernels filtered out of ncu) (production stays stopped afterwards: user authorization 2026-12-18).
#   G   ncu, whole decode-step graphs (--graph-profiling graph: every stream's concurrency kept): duration, DRAM bytes,
#       DRAM throughput, L2 hit rate, SM throughput; production environment, doc_8192, AHEAD=16 (production) and AHEAD=0
#   N   NInfer's per-kernel timeline: host nsys mounted read-only into the ninfer-serve container (CUDA trace, graph nodes),
#       one captured 256-token greedy decode per length after an uncaptured request that leaves the prompt cached
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/dig475b"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"; chmod 777 "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
P="$HOME/qwen4-prod"; F="$P/bin/astral"; PROD=openclaw-qwen38-next.service
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"; OV="$MODELS/qwen4/swift-attn-overlay@b4be5d4"
A="$MODELS/qwen4/ninfer-gsq-iq3s"; W=Qwen4-35B-A3B-GSQ-RCO-IQ3_S-ninfer-v3.ninfer; T=Qwen4-35B-A3B-ngram-table-IQ4_NL-ninfer-v3.ninfer
IMG=ninfer-all:diag472; NCU=/usr/local/cuda-12.3/bin/ncu; NSD=/opt/nvidia/nsight-systems/2023.3.3; NAME=ninfer-dig475; PORT=18999
cd "$LAB" || exit 1
python3 -IB - "$P/run.sh" "$Q/prod_env.sh" <<'PY'
import sys
s = open(sys.argv[1]).read()
i = s.index('\nexec ')
open(sys.argv[2], "w").write(s[:i + 1] + 'env | grep -E "^(ASTRAL_|CUDA_MODULE_LOADING=)" | grep -v "^ASTRAL_REQUEST_LOG=" | sort\n')
PY
bash "$Q/prod_env.sh" > "$Q/prod_env.txt" 2>/dev/null; rm -f "$Q/prod_env.sh"
grep -q -i -E "key|secret|token=" "$Q/prod_env.txt" && { log "unexpected variable names in prod_env.txt"; exit 1; }
for v in $(compgen -v ASTRAL_); do unset "$v"; done
mapfile -t EV < "$Q/prod_env.txt"
cp "$LAB/runs/q4/l0_w1/doc_8192.ids" "$Q/" || exit 1
"$LAB/venv-q4/bin/python" -IB - "$M/tokenizer-compat/tokenizer.json" "$LAB/runs/q4/l0_w1/doc_204800.ids" "$Q" <<'PY' || exit 1
import json, sys
from tokenizers import Tokenizer
tok = Tokenizer.from_file(sys.argv[1]); ids = [int(x) for x in open(sys.argv[2]).read().split()]
for n in (8192, 131072):
    body = {"model": "ninfer", "messages": [{"role": "user", "content": tok.decode(ids[:n], skip_special_tokens=False)}],
            "max_tokens": 256, "temperature": 0, "ignore_eos": True, "stream": False}
    json.dump(body, open("%s/req_%d.json" % (sys.argv[3], n), "w"))
PY
log "binary $(sha256sum "$F" | cut -c1-16); env $(wc -l < "$Q/prod_env.txt") variables; prod $(systemctl is-active "$PROD")"
GUARD_BAD=0
finish() { docker stop -t 20 "$NAME" > /dev/null 2>&1; log "production left stopped ($(systemctl is-active "$PROD")), guard_bad=$GUARD_BAD"; log "DIG475B_DONE"; }
g() { guard > "$Q/guard_$1.txt" 2>&1 || { GUARD_BAD=1; log "guard rc=3 at $1"; exit 3; }; }
if systemctl is-active --quiet "$PROD"; then
  RL="$P/logs/requests.jsonl"
  for i in $(seq 90); do age=$(( $(date +%s) - $(stat -c %Y "$RL") )); [ "$age" -ge 60 ] && break; sleep 10; done
  log "request log idle ${age}s"
fi
g before
trap finish EXIT
sudo -n /usr/bin/systemctl stop "$PROD"; log "prod stop rc=$? ($(systemctl is-active "$PROD"))"
for i in $(seq 90); do used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1); [ "$used" -lt 1024 ] && break; sleep 2; done
log "GPU after stop: $(nvidia-smi --query-gpu=memory.used,clocks.sm,temperature.gpu,power.draw --format=csv,noheader)"
t0=$(date +%s); ionice -c3 nice -n 19 cat "$M"/*.safetensors "$D"/*.safetensors "$IQ" "$OV"/* "$A/$W" "$A/$T" > /dev/null 2>&1; log "page cache: read in $(( $(date +%s) - t0 )) s"
MET=gpu__time_duration.sum,dram__bytes_read.sum,dram__bytes_write.sum,lts__t_sector_hit_rate.pct,dram__throughput.avg.pct_of_peak_sustained_elapsed,sm__throughput.avg.pct_of_peak_sustained_elapsed,lts__t_sectors_srcunit_tex_op_read.sum,lts__t_sectors_srcunit_tex_op_read_lookup_miss.sum
for arm in "A16 16" "A0 0"; do
  set -- $arm; s="G_$1"
  timeout 3600 sudo -n "$NCU" --profile-from-start off --clock-control none --cache-control none --graph-profiling graph --kernel-name regex:"^(?!astral_dsp|astral_gemv_q8_0)" --metrics $MET \
    -f -o "$Q/$s" env "${EV[@]}" ASTRAL_Q4_AHEAD=$2 ASTRAL_PROF_PHASES=decode "$F" qwen4-prof "$M" "$Q/${s}_prof" --capacity 206848 --tmax 4096 \
    --decode 4 --verify 3,8 --reps 1 --gap-ms 100 --draft "$D" @"$Q/doc_8192.ids" > "$Q/$s.log" 2>&1
  log "$s rc=$?: $(grep -E '==PROF==|==ERROR==|==WARNING==|rror' "$Q/$s.log" | tail -2 | tr '\n' ' ' | cut -c1-240)"; g "$s"
  "$NCU" --import "$Q/$s.ncu-rep" --csv --page raw --metrics $MET > "$Q/$s.csv" 2> "$Q/$s.csv.err"; log "$s csv rows $(wc -l < "$Q/$s.csv")"
done
# N: NInfer under nsys inside its container
docker run -d --rm --name "$NAME" --user "$(id -u):$(id -g)" --gpus all -p 127.0.0.1:$PORT:8080 -v "$A:/m:ro" -v "$NSD:/nsys:ro" -v "$Q:/out" \
  --entrypoint /nsys/bin/nsys $IMG launch --session-new=nn --trace=cuda --cuda-graph-trace=node --sample=none --cpuctxsw=none \
  /opt/ninfer/multi/ninfer-serve /m/$W --ngram-table /m/$T --host 0.0.0.0 --port 8080 --model-id ninfer --spec none --kv-dtype fp8 \
  --max-context 135168 --max-concurrency 1 --no-thinking --no-webui > "$Q/ncontainer.id" 2> "$Q/ncontainer.err" || { log "docker run failed: $(tail -2 "$Q/ncontainer.err")"; exit 1; }
ok=0; for i in $(seq 120); do curl -s -m 3 http://127.0.0.1:$PORT/v1/models 2>/dev/null | grep -q ninfer && { ok=1; break; }; docker inspect "$NAME" > /dev/null 2>&1 || break; sleep 5; done
docker logs "$NAME" > "$Q/nserve.log" 2>&1
[ "$ok" = 1 ] || { log "ninfer under nsys not ready: $(tail -4 "$Q/nserve.log" | tr '\n' ' ' | cut -c1-400)"; exit 1; }
log "ninfer under nsys ready"
for n in 8192 131072; do
  curl -s -m 1800 -o "$Q/Nwarm_$n.json" -H "Content-Type: application/json" --data-binary @"$Q/req_$n.json" http://127.0.0.1:$PORT/v1/chat/completions
  docker exec "$NAME" /nsys/bin/nsys start --session=nn --output=/out/N_$n --force-overwrite=true > "$Q/nstart_$n.log" 2>&1
  curl -s -m 1800 -o "$Q/Ncap_$n.json" -w "%{http_code} %{time_total}" -H "Content-Type: application/json" --data-binary @"$Q/req_$n.json" http://127.0.0.1:$PORT/v1/chat/completions > "$Q/Ncap_$n.http"
  docker exec "$NAME" /nsys/bin/nsys stop --session=nn > "$Q/nstop_$n.log" 2>&1
  log "N_$n http $(cat "$Q/Ncap_$n.http"): $(python3 -IB -c 'import json,sys; t=json.load(open(sys.argv[1])).get("timings") or {}; print("prompt_n", t.get("prompt_n"), "predicted_n", t.get("predicted_n"), "ms/token %.4f" % (t["predicted_ms"]/t["predicted_n"]) if t.get("predicted_n") else "-")' "$Q/Ncap_$n.json" 2>&1 | tail -1); start: $(tail -1 "$Q/nstart_$n.log" | cut -c1-120); stop: $(tail -1 "$Q/nstop_$n.log" | cut -c1-160)"
  g "N_$n"
done
docker stop -t 20 "$NAME" > /dev/null 2>&1; docker logs "$NAME" >> "$Q/nserve.log" 2>&1
for n in 8192 131072; do [ -f "$Q/N_$n.nsys-rep" ] && /usr/local/cuda-12.3/bin/nsys export --type sqlite -o "$Q/N_$n.sqlite" -f true "$Q/N_$n.nsys-rep" > /dev/null 2>&1; log "N_$n sqlite $(ls -la "$Q/N_$n.sqlite" 2>/dev/null | awk '{print $5}')"; done
g after

#!/usr/bin/env bash
# v3.0.475 deep dig, session 2 (production stays stopped: user authorization 2026-12-18).
#   E  causal A/B on our engine: ASTRAL_Q4_HC_Q8=0/1 (trunk HC down/inject stacks in Q8_0, existing fork code since fc3c8e8),
#      qwen4-spec plain + speculative decode after 8,192 tokens (ABAB) and 131,072 tokens (AB), production binary and env otherwise
#   N  NInfer under nsys inside its container (CUDA trace, graph nodes), capture from process start: model load, one warm
#      8,192-token request, one identical request (prompt cached), 256 greedy tokens each
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/dig475c"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"; chmod 777 "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
P="$HOME/qwen4-prod"; F="$P/bin/astral"; PROD=openclaw-qwen38-next.service
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
A="$MODELS/qwen4/ninfer-gsq-iq3s"; W=Qwen4-35B-A3B-GSQ-RCO-IQ3_S-ninfer-v3.ninfer; T=Qwen4-35B-A3B-ngram-table-IQ4_NL-ninfer-v3.ninfer
IMG=ninfer-all:diag472; NSD=/opt/nvidia/nsight-systems/2023.3.3; NAME=ninfer-dig475c; PORT=18999
cd "$LAB" || exit 1
for v in $(compgen -v ASTRAL_); do unset "$v"; done
cp "$LAB/runs/q4/dig475b/prod_env.txt" "$LAB/runs/q4/dig475b/req_8192.json" "$Q/" || exit 1
mapfile -t EV < "$Q/prod_env.txt"
for n in 8192 131072; do head -c 2000000 "$LAB/runs/q4/l0_w1/doc_204800.ids" > /dev/null; done
python3 -IB - "$LAB/runs/q4/l0_w1/doc_204800.ids" "$Q" <<'PY' || exit 1
import sys
ids = open(sys.argv[1]).read().split()
for n in (8192, 131072):
    open("%s/doc_%d.ids" % (sys.argv[2], n), "w").write(" ".join(ids[:n]) + "\n")
PY
cmp -s "$Q/doc_8192.ids" "$LAB/runs/q4/l0_w1/doc_8192.ids" && log "doc_8192.ids equals l0_w1/doc_8192.ids" || log "doc_8192.ids differs from l0_w1 copy (whitespace?)"
log "binary $(sha256sum "$F" | cut -c1-16); env $(wc -l < "$Q/prod_env.txt") variables; prod $(systemctl is-active "$PROD")"
GUARD_BAD=0
finish() { docker stop -t 30 "$NAME" > /dev/null 2>&1; docker rm -f "$NAME" > /dev/null 2>&1; log "production left stopped ($(systemctl is-active "$PROD")), guard_bad=$GUARD_BAD"; log "DIG475C_DONE"; }
g() { guard > "$Q/guard_$1.txt" 2>&1 || { GUARD_BAD=1; log "guard rc=3 at $1"; exit 3; }; }
systemctl is-active --quiet "$PROD" && { log "production is running: not part of this session"; exit 1; }
g before
trap finish EXIT
for i in $(seq 90); do used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1); [ "$used" -lt 1024 ] && break; sleep 2; done
log "GPU: $(nvidia-smi --query-gpu=memory.used,clocks.sm,temperature.gpu,power.draw --format=csv,noheader)"
t0=$(date +%s); ionice -c3 nice -n 19 cat "$M"/*.safetensors "$D"/*.safetensors "$A/$W" "$A/$T" > /dev/null 2>&1; log "page cache: read in $(( $(date +%s) - t0 )) s"
summ() { python3 -IB - "$1" <<'PY' 2>&1 | tail -1
import json, sys
d = json.load(open(sys.argv[1])); out = []
for k, v in d.items():
    if isinstance(v, dict) and v.get("steps"):
        ms = v.get("decode_ms", v.get("ms", 0)); toks = v.get("tokens", v["steps"])
        out.append("%s %.4f ms/step, %.4f ms/token (%s steps, %s tokens)" % (k, ms / v["steps"], ms / toks, v["steps"], toks))
print("; ".join(out) or ("keys " + " ".join(d.keys())))
PY
}
for spec in "8192 0 1" "8192 1 1" "8192 0 2" "8192 1 2" "131072 0 1" "131072 1 1"; do
  set -- $spec; s="E_$1_q$2_r$3"
  env "${EV[@]}" ASTRAL_Q4_HC_Q8=$2 timeout 1800 "$F" qwen4-spec "$M" "$D" "$Q/$s" --n 256 --capacity 206848 --tmax 4096 @"$Q/doc_$1.ids" > "$Q/$s.log" 2>&1
  rc=$?; log "$s rc=$rc: $(summ "$Q/$s.json") | $(grep -m1 -o 'dense[^|]*' "$Q/$s.log" | cut -c1-80)"; g "$s"
done
# N: NInfer under nsys, capture from the start
docker rm -f "$NAME" > /dev/null 2>&1
docker run -d --name "$NAME" --user "$(id -u):$(id -g)" -e HOME=/tmp --gpus all -p 127.0.0.1:$PORT:8080 -v "$A:/m:ro" -v "$NSD:/nsys:ro" -v "$Q:/out" \
  --entrypoint /nsys/bin/nsys $IMG launch --session-new=nn --trace=cuda --cuda-graph-trace=node \
  /opt/ninfer/multi/ninfer-serve /m/$W --ngram-table /m/$T --host 0.0.0.0 --port 8080 --model-id ninfer --spec none --kv-dtype fp8 \
  --max-context 135168 --max-concurrency 1 --no-thinking --no-webui > "$Q/ncontainer.id" 2> "$Q/ncontainer.err" || { log "docker run failed: $(tail -2 "$Q/ncontainer.err")"; exit 1; }
docker exec "$NAME" /nsys/bin/nsys start --session=nn --sample=none --cpuctxsw=none --output=/out/N_8192 --force-overwrite=true > "$Q/nstart.log" 2>&1
log "nsys start: $(tail -1 "$Q/nstart.log" | cut -c1-160)"
ok=0; for i in $(seq 120); do curl -s -m 3 http://127.0.0.1:$PORT/v1/models 2>/dev/null | grep -q ninfer && { ok=1; break; }; docker inspect "$NAME" > /dev/null 2>&1 || break; sleep 5; done
[ "$ok" = 1 ] || { docker logs "$NAME" > "$Q/nserve.log" 2>&1; log "ninfer under nsys not ready: $(tail -4 "$Q/nserve.log" | tr '\n' ' ' | cut -c1-400)"; exit 1; }
log "ninfer under nsys ready"
for r in warm cap; do
  curl -s -m 1800 -o "$Q/N_$r.json" -w "%{http_code} %{time_total}" -H "Content-Type: application/json" --data-binary @"$Q/req_8192.json" http://127.0.0.1:$PORT/v1/chat/completions > "$Q/N_$r.http"
  log "N_$r http $(cat "$Q/N_$r.http"): $(python3 -IB -c 'import json,sys; t=json.load(open(sys.argv[1])).get("timings") or {}; print("prompt_n", t.get("prompt_n"), "prompt_ms", t.get("prompt_ms"), "predicted_n", t.get("predicted_n"), "ms/token %.4f" % (t["predicted_ms"]/t["predicted_n"]) if t.get("predicted_n") else "-")' "$Q/N_$r.json" 2>&1 | tail -1)"
done
docker exec "$NAME" /nsys/bin/nsys stop --session=nn > "$Q/nstop.log" 2>&1
log "nsys stop: $(tail -2 "$Q/nstop.log" | tr '\n' ' ' | cut -c1-200)"
docker logs "$NAME" > "$Q/nserve.log" 2>&1
docker stop -t 30 "$NAME" > /dev/null 2>&1; docker rm -f "$NAME" > /dev/null 2>&1
g N
[ -f "$Q/N_8192.nsys-rep" ] && nice /usr/local/cuda-12.3/bin/nsys export --type sqlite -o "$Q/N_8192.sqlite" -f true "$Q/N_8192.nsys-rep" > "$Q/nexport.log" 2>&1
log "N sqlite $(ls -la "$Q/N_8192.sqlite" 2>/dev/null | awk '{print $5}')"
g after

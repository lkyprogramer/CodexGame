#!/usr/bin/env bash
# v3.0.473 diagnostic round, third window: same-card NInfer plain decode through ninfer-serve, which accepts the
# n-gram table (q4_diag472.sh / q4_diag472b.sh: ninfer_bench cannot pass it). Prompts: the first 8,192 / 32,768 / 131,072
# ids of doc_204800 (T17 corpus) decoded to text with the Qwen4 tokenizer, sent as one user message (chat template adds a
# few tokens); greedy, ignore_eos, 256 tokens, 3 requests per length; decode speed from the response's timings
# (predicted_n / predicted_ms) and, as a check, from wall time of requests that reuse the cached prompt.
# Server: --spec none (no drafts), --kv-dtype fp8, --max-concurrency 1, thinking off, port published on 127.0.0.1 only;
# model and table mounted read-only. Production is restarted on exit unless the driver guard fails.
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/diag472c"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
P="$HOME/qwen4-prod"; PROD=openclaw-qwen38-next.service; NAME=ninfer-diag472c; PORT=18999
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"
A="$MODELS/qwen4/ninfer-gsq-iq3s"; W=Qwen4-35B-A3B-GSQ-RCO-IQ3_S-ninfer-v3.ninfer; T=Qwen4-35B-A3B-ngram-table-IQ4_NL-ninfer-v3.ninfer
IMG=ninfer-all:diag472
cd "$LAB" || exit 1
"$LAB/venv-q4/bin/python" -IB - "$M/tokenizer-compat/tokenizer.json" "$LAB/runs/q4/l0_w1/doc_204800.ids" "$Q" <<'PY' || { log "prompt build failed"; exit 1; }
import json, sys
from tokenizers import Tokenizer
tok = Tokenizer.from_file(sys.argv[1]); ids = [int(x) for x in open(sys.argv[2]).read().split()]
for n in (8192, 32768, 131072):
    text = tok.decode(ids[:n], skip_special_tokens=False)
    body = {"model": "ninfer", "messages": [{"role": "user", "content": text}], "max_tokens": 256, "temperature": 0,
            "ignore_eos": True, "stream": False}
    json.dump(body, open("%s/req_%d.json" % (sys.argv[3], n), "w"))
    print(n, len(text), "chars")
PY
log "prompts: $(ls "$Q"/req_*.json | wc -l); image $(docker image inspect $IMG --format '{{.Id}}' | cut -c1-19)"
GUARD_BAD=0
finish() {
  docker stop -t 20 "$NAME" > /dev/null 2>&1; log "ninfer container stopped"
  if [ "$GUARD_BAD" = 0 ]; then
    sudo -n /usr/bin/systemctl start "$PROD"; log "prod start rc=$?"
    for i in $(seq 60); do curl -s -m 3 -o /dev/null -w "%{http_code}" http://127.0.0.1:18343/v1/models 2>/dev/null | grep -q 200 && break; sleep 5; done
    log "prod $(systemctl is-active "$PROD"); /v1/models $(curl -s -m 3 -o /dev/null -w "%{http_code}" http://127.0.0.1:18343/v1/models)"
  else log "guard failed: production left stopped"; fi
  log "DIAG472C_DONE"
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
log "GPU after stop: $(nvidia-smi --query-gpu=memory.used,clocks.sm,temperature.gpu,power.draw,power.limit --format=csv,noheader)"
t0=$(date +%s); ionice -c3 nice -n 19 cat "$A/$W" "$A/$T" > /dev/null 2>&1; log "page cache: read in $(( $(date +%s) - t0 )) s"
docker run -d --rm --name "$NAME" --gpus all -p 127.0.0.1:$PORT:8080 -v "$A:/m:ro" --entrypoint /opt/ninfer/multi/ninfer-serve $IMG \
  /m/$W --ngram-table /m/$T --host 0.0.0.0 --port 8080 --model-id ninfer --spec none --kv-dtype fp8 --max-context 135168 \
  --max-concurrency 1 --no-thinking --no-webui > "$Q/container.id" 2> "$Q/container.err" || { log "docker run failed: $(tail -2 "$Q/container.err")"; exit 1; }
( while :; do nvidia-smi --query-gpu=memory.used,clocks.sm,clocks.mem,power.draw --format=csv,noheader,nounits; sleep 1; done ) > "$Q/serve.smi" 2>/dev/null & SP=$!
ok=0; for i in $(seq 120); do curl -s -m 3 http://127.0.0.1:$PORT/v1/models 2>/dev/null | grep -q ninfer && { ok=1; break; }; docker inspect "$NAME" > /dev/null 2>&1 || break; sleep 5; done
docker logs "$NAME" > "$Q/serve.log" 2>&1
[ "$ok" = 1 ] || { log "server not ready: $(tail -3 "$Q/serve.log" | tr '\n' ' ' | cut -c1-300)"; kill $SP; exit 1; }
log "server ready: $(grep -i -E 'kv|context|table|spec|graph' "$Q/serve.log" | tail -4 | tr '\n' ' ' | cut -c1-400)"
for n in 8192 32768 131072; do for r in 1 2 3; do
  s="R_${n}_r$r"
  curl -s -m 1800 -o "$Q/$s.json" -w "%{http_code} %{time_total}" -H "Content-Type: application/json" --data-binary @"$Q/req_$n.json" http://127.0.0.1:$PORT/v1/chat/completions > "$Q/$s.http"
  log "$s http $(cat "$Q/$s.http"): $(python3 -IB -c '
import json, sys
d = json.load(open(sys.argv[1])); t = d.get("timings") or {}; u = d.get("usage") or {}
pn, pm = t.get("predicted_n"), t.get("predicted_ms")
print("prompt_n %s cache_n %s prompt_ms %s predicted_n %s predicted_ms %s -> %s ms/token; usage %s/%s" % (t.get("prompt_n"), t.get("cache_n"), t.get("prompt_ms"), pn, pm, ("%.4f" % (pm / pn)) if pn and pm else "-", u.get("prompt_tokens"), u.get("completion_tokens")))' "$Q/$s.json" 2>&1 | tail -1 | cut -c1-300)"
  g "$s"
done; done
kill $SP 2>/dev/null
docker logs "$NAME" > "$Q/serve.log" 2>&1
g after

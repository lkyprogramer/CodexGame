#!/usr/bin/env bash
# v3.0.516: closing measurement of the deployed configuration (fork 535540a, preset qwen4-rtx4090@1), one production stop.
#   P  qwen4-spec, --n 512, capacity 206,848, on doc_8192 (first ids of doc_32768), doc_32768, doc_131072, doc_204800 (the prompts of the
#      Q4-16 acceptance panel): F = the deployed binary, preset and draft; O = the 2026-12-13 acceptance (binary 805bf505, its environment, the
#      published draft). Order: F warm-up (thrown away), F1 O1 [N] O2 F2.
#   N  NInfer (image ninfer-all:diag472, the build measured on 2026-12-18), --spec none, KV fp8, same prompts as text with a first line per
#      length so that no length reuses another one's cache; a warm-up request, then 3 requests per length (the first is the cold prefill).
#   S  service level, scratch/gov/gate.sh on the deployed run.sh: ref (1 client), par2, par3, par4, pi replay.
#   Q  quality, R = R0 (NVFP4 experts, original attention, ASTRAL_P1_PREFILL=all DENSE=q8 KV=fp8, --no-draft --ctx 40960), A = deployed run.sh:
#      q4_task_panel_h.py --suite hmath-14,hcode-10,instr-6, greedy + think seeds 1-8 (270 requests per arm), and the 208 evalset items of
#      KV-3 without thinking, 2 replicates (416 per arm). Decided before the run, evaluated by final_verdict.py:
#        FI1 all records present, no request errors, same items;
#        FI2 think (240): SIGNAL when A < R - 12 and the one-sided exact sign test over discordant (item, seed) pairs has p < 0.05;
#        FI3 evalset (416): SIGNAL when A < R - 17 and the same test has p < 0.05. Item-clustered bootstrap intervals are reported with both.
# Production is stopped after 120 s without requests and started again on exit, unless the driver guard fails.
# usage (from $LAB): (setsid bash scratch/final/final_panel.sh > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/final516"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
P="$HOME/qwen4-prod"; PROD=openclaw-qwen38-next.service; NAME=ninfer-final516; NP=18999
F="$LAB/runs/q4/bin/astral-q4-535540a4"; O="$LAB/runs/q4/bin/astral-q4-805bf505"; R0B="$LAB/runs/q4/bin/astral-q4-5b140dfe"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; DO="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"; DF="$P/draft/dflash2-ft-d2f2892f"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"; OV="$MODELS/qwen4/swift-attn-overlay@b4be5d4"
A="$MODELS/qwen4/ninfer-gsq-iq3s"; W=Qwen4-35B-A3B-GSQ-RCO-IQ3_S-ninfer-v3.ninfer; T=Qwen4-35B-A3B-ngram-table-IQ4_NL-ninfer-v3.ninfer
IMG=ninfer-all:diag472; QG="$LAB/runs/queue_20261207g"; CORPUS="$LAB/runs/t17/inputs/corpus.txt"
cd "$LAB" || exit 1
for f in "$F" "$O" "$R0B"; do [ -x "$f" ] || { log "missing $f"; exit 1; }; done
[ -d "$DF" ] && [ -s "$A/$W" ] && [ -s "$CORPUS" ] || { log "missing draft, NInfer artifact or corpus"; exit 1; }
[ "$(sha256sum "$F" | cut -c1-16)" = "$(sha256sum "$P/bin/astral" | cut -c1-16)" ] || { log "F is not the deployed binary"; exit 1; }
for v in $(compgen -v ASTRAL_); do unset "$v"; done
export CUDA_MODULE_LOADING=EAGER
EF="$("$F" settings qwen4-rtx4090@1 | grep -E '^ASTRAL_[A-Z0-9_]+=' | tr '\n' ' ') ASTRAL_Q4_EXPERTS_GGUF=$IQ ASTRAL_Q4_OVERLAY=$OV ASTRAL_Q4_DRAFT_VOCAB=$P/draft_vocab_freq64k.txt"
EO="$(sed -n '/^HK=/,/^E=/p' "$LAB/scratch/q4_16_panel.sh" > "$Q/env_o.sh"; . "$Q/env_o.sh"; echo "$E")"
[ "$(echo "$EF" | wc -w)" -gt 60 ] && [ "$(echo "$EO" | wc -w)" -gt 40 ] || { log "environment not as expected"; exit 1; }
"$LAB/venv-q4/bin/python" -IB - "$M/tokenizer-compat/tokenizer.json" "$QG" "$Q" <<'PY' || { log "prompt build failed"; exit 1; }
import json, sys
from tokenizers import Tokenizer
tok = Tokenizer.from_file(sys.argv[1]); qg, q = sys.argv[2:]
ids = {n: [int(x) for x in open("%s/doc_%d.ids" % (qg, n)).read().split()] for n in (32768, 131072, 204800)}
ids[8192] = ids[32768][:8192]; ids[0] = ids[131072][60000:64096]
open(q + "/doc_8192.ids", "w").write(" ".join(map(str, ids[8192])))
for n, x in ids.items():
    body = {"model": "ninfer", "messages": [{"role": "user", "content": "Document %d.\n" % n + tok.decode(x, skip_special_tokens=False)}],
            "max_tokens": 512, "temperature": 0, "ignore_eos": True, "stream": False}
    json.dump(body, open("%s/req_%d.json" % (q, n), "w"))
PY
used_mib() { nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1; }
GUARD_BAD=0; SP=; STOPPED=0
finish() {
  trap - EXIT
  [ -n "$SP" ] && kill "$SP" 2>/dev/null
  docker stop -t 20 "$NAME" > /dev/null 2>&1
  rm -f "$Q"/req_*.json
  if [ "$STOPPED" = 1 ] && [ "$GUARD_BAD" = 0 ]; then
    for _ in $(seq 60); do [ "$(used_mib)" -lt 1024 ] && break; sleep 2; done
    sudo -n /usr/bin/systemctl start "$PROD"; log "prod start rc=$?"
    for _ in $(seq 60); do curl -s -m 3 -o /dev/null -w "%{http_code}" http://127.0.0.1:18345/ready 2>/dev/null | grep -q 200 && break; sleep 5; done
    log "prod $(systemctl is-active "$PROD"); /ready $(curl -s -m 3 -o /dev/null -w "%{http_code}" http://127.0.0.1:18345/ready)"
  elif [ "$GUARD_BAD" = 1 ]; then log "guard failed: production left stopped"; fi
  log FINAL_DONE
}
g() { guard > "$Q/guard_$1.txt" 2>&1 || { GUARD_BAD=1; log "guard rc=3 at $1"; exit 3; }; }
RL="$P/logs/requests.jsonl"
for _ in $(seq 180); do age=$(( $(date +%s) - $(stat -c %Y "$RL") )); [ "$age" -ge 120 ] && break; sleep 10; done
[ "$age" -ge 120 ] || { log "production busy for 30 min: not stopping"; exit 1; }
g before
trap finish EXIT
trap 'exit 1' TERM INT
log "script $(sha256sum "$0" | cut -c1-16); request log idle $age s; stopping production"
sudo -n /usr/bin/systemctl stop "$PROD"; log "prod stop rc=$?"; STOPPED=1
for _ in $(seq 90); do [ "$(used_mib)" -lt 1024 ] && break; sleep 2; done
[ "$(used_mib)" -lt 1024 ] || { log "GPU still busy ($(used_mib) MiB)"; exit 1; }
log "GPU after stop: $(nvidia-smi --query-gpu=memory.used,clocks.sm,temperature.gpu,power.limit --format=csv,noheader)"
t0=$(date +%s); ionice -c3 nice -n 19 cat "$M"/*.safetensors "$DO"/*.safetensors "$DF"/*.safetensors "$IQ" "$OV"/* > /dev/null 2>&1; log "page cache: $(( $(date +%s) - t0 )) s"

spec() {  # name, binary, draft, env, ids
  env $4 timeout 1800 "$2" qwen4-spec "$M" "$3" "$Q/$1" --n 512 --capacity 206848 --tmax 4096 @"$5" > "$Q/$1.log" 2>&1
  log "$1 rc=$?: $(python3 -IB -c 'import json,sys
o=json.load(open(sys.argv[1])); p=o["plain"]; s=o["spec"]
print("prefill %.0f ms, plain %.4f ms/step, spec %.4f ms/token" % (s["prefill_ms"], p["decode_ms"]/p["steps"], s["decode_ms"]/max(s["produced"],1)))' "$Q/$1.json" 2>&1 | tail -1 | cut -c1-200)"; g "$1"
}
round() {  # arm, round
  local n ids
  for n in 8192 32768 131072 204800; do
    ids="$QG/doc_$n.ids"; [ $n = 8192 ] && ids="$Q/doc_8192.ids"
    if [ "$1" = F ]; then spec "F_$n"_r$2 "$F" "$DF" "$EF" "$ids"; else spec "O_$n"_r$2 "$O" "$DO" "$EO" "$ids"; fi
  done
}
spec F_warm "$F" "$DF" "$EF" "$Q/doc_8192.ids"
[ -s "$Q/F_warm.json" ] || { log "the deployed configuration does not run in qwen4-spec: $(tail -2 "$Q/F_warm.log" | tr '\n' ' ' | cut -c1-300)"; exit 1; }
round F 1; round O 1

ninfer() {  # max context
  docker run -d --rm --name "$NAME" --gpus all -p 127.0.0.1:$NP:8080 -v "$A:/m:ro" --entrypoint /opt/ninfer/multi/ninfer-serve $IMG \
    /m/$W --ngram-table /m/$T --host 0.0.0.0 --port 8080 --model-id ninfer --spec none --kv-dtype fp8 --max-context "$1" \
    --max-concurrency 1 --no-thinking --no-webui > "$Q/container.id" 2> "$Q/container.err" || return 1
  for _ in $(seq 120); do
    curl -s -m 3 http://127.0.0.1:$NP/v1/models 2>/dev/null | grep -q ninfer && return 0
    docker inspect "$NAME" > /dev/null 2>&1 || break; docker logs "$NAME" > "$Q/ninfer_$1.log" 2>&1; sleep 5
  done
  docker stop -t 20 "$NAME" > /dev/null 2>&1; sleep 5; return 1
}
ionice -c3 nice -n 19 cat "$A/$W" "$A/$T" > /dev/null 2>&1
CTX=206848; ninfer $CTX || { log "NInfer not up at $CTX: $(tail -2 "$Q/ninfer_$CTX.log" 2>/dev/null | tr '\n' ' ' | cut -c1-250)"; CTX=135168; ninfer $CTX || CTX=0; }
if [ $CTX != 0 ]; then
  log "NInfer up, max context $CTX, image $(docker image inspect $IMG --format '{{.Id}}' | cut -c8-23), $(used_mib) MiB used"
  for n in 0 8192 32768 131072 204800; do [ $n -lt $CTX ] || continue; for r in 1 2 3; do
    [ $n = 0 ] && [ $r -gt 1 ] && continue
    curl -s -m 1800 -o "$Q/N_$n"_r$r.json -H "Content-Type: application/json" --data-binary @"$Q/req_$n.json" http://127.0.0.1:$NP/v1/chat/completions
    log "N_$n"_r$r "$(python3 -IB -c 'import json,sys
t=json.load(open(sys.argv[1])).get("timings") or {}
print("prompt_n %s cache_n %s prompt_ms %s; %s tokens %.4f ms/token" % (t.get("prompt_n"), t.get("cache_n"), t.get("prompt_ms"), t.get("predicted_n"), t["predicted_ms"]/t["predicted_n"]))' "$Q/N_$n"_r$r.json 2>&1 | tail -1 | cut -c1-200)"; g "N_$n"_r$r
  done; done
  docker logs "$NAME" > "$Q/ninfer_$CTX.log" 2>&1
  docker stop -t 20 "$NAME" > /dev/null 2>&1
else log "NInfer did not start"; fi
for _ in $(seq 60); do [ "$(used_mib)" -lt 1024 ] && break; sleep 2; done
ionice -c3 nice -n 19 cat "$M"/*.safetensors "$IQ" "$OV"/* > /dev/null 2>&1
round O 2; round F 2

bash "$LAB/scratch/gov/gate.sh" final516 "S|$F||ref,par2,par3,par4,pi" > /dev/null 2>&1
sed 's/^/  gate: /' "$LAB/runs/q4/gov/final516/STATUS" >> "$Q/STATUS"
grep -q 'guard rc=3' "$LAB/runs/q4/gov/final516/STATUS" && { GUARD_BAD=1; exit 3; }

python3 -IB scratch/q4_task_panel_h.py --self-check > "$Q/self_check.json" || { log "self-check failed"; exit 1; }
sed -e 's#^export ASTRAL_REQUEST_LOG=.*#export ASTRAL_REQUEST_LOG="$QLOG"#' -e 's#--port 18343#--port 18355#' "$P/run.sh" > "$Q/run_a.sh"
grep -q 'port 18355' "$Q/run_a.sh" && grep -q 'QLOG' "$Q/run_a.sh" || { log "run.sh not as expected"; exit 1; }
quality() {  # arm, tag
  local ok=1; [ "$(used_mib)" -lt 1024 ] || sleep 20
  case $2 in
    A) QLOG="$Q/reqlog_A.jsonl" sh "$Q/run_a.sh" > "$Q/serve_$2.log" 2>&1 & ;;
    R|Rold) local b="$F"; [ $2 = Rold ] && b="$R0B"
       env ASTRAL_P1_PREFILL=all ASTRAL_Q4_DENSE=q8 ASTRAL_Q4_KV=fp8 ASTRAL_REQUEST_LOG="$Q/reqlog_R.jsonl" "$b" serve-qwen4 "$M" --no-draft --ctx 40960 --tmax 4096 --port 18355 > "$Q/serve_$2.log" 2>&1 & ;;
  esac
  SP=$!
  for _ in $(seq 600); do curl -sf -m 3 http://127.0.0.1:18355/health > /dev/null 2>&1 && { ok=0; break; }; kill -0 $SP 2>/dev/null || break; sleep 1; done
  if [ $ok = 0 ]; then
    log "$2 up, $(used_mib) MiB used"
    timeout 14400 python3 -IB scratch/q4_task_panel_h.py http://127.0.0.1:18355 "$CORPUS" $1 "$Q/ph_$1.jsonl" --suite hmath-14,hcode-10,instr-6 --seeds 8 --max-tokens 16384 > "$Q/ph_$1.txt" 2>&1
    log "$2 panel rc=$?: $(tail -1 "$Q/ph_$1.txt" | cut -c1-200)"
    for r in 1 2; do timeout 7200 bash scratch/n24/eval2.sh scratch/kv3/items.jsonl http://127.0.0.1:18355 "$Q/ev_$1$r" nothink $r > "$Q/ev_$1$r.txt" 2>&1; log "$2 evalset $r rc=$?: $(tail -1 "$Q/ev_$1$r.txt" | cut -c1-200)"; done
  else log "$2 did not come up: $(tail -2 "$Q/serve_$2.log" | tr '\n' ' ' | cut -c1-300)"; fi
  kill $SP 2>/dev/null; wait $SP 2>/dev/null; SP=; g "Q_$2"; return $ok
}
quality A A
quality R R || quality R Rold
g after
python3 -IB scratch/final/final_verdict.py "$Q" > "$Q/verdict.txt" 2>&1; log "verdict rc=$?"

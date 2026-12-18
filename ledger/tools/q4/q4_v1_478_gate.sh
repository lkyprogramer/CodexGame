#!/usr/bin/env bash
# v3.0.478 V1 server gate (user go 2026-12-18): fork 9f075d4 ASTRAL_Q4_Q6MMA_PIPE=1 (astral_gemv_q6_mma_p for matrices of fewer than
# 256 row blocks; the 8-warp form's bits). Windows v1w3 / v1w4: qwen4-prof verify -0.21 to -0.26 ms at widths 4-8, spec tokens
# identical. Arms, one round each in this order on the HX54b round-1 content (as A0, v3.0.476):
#   P  production binary (cc8ebbd) with the production run.sh environment (v3.0.465)
#   N  the fork 9f075d4 binary, the same environment + ASTRAL_Q4_Q6MMA_PIPE=1
# Content: q4_http_dec.py at 32768 and 204800 tokens (12 greedy questions each, max_tokens 256), evalset.py F1,F2,F3,NEG seeds 0-19
# greedy (420 items) and think seeds 0-4 (105 items), max_tokens 4096, with the server request log. Declared before the run
# (q4_v1_478_gate_verdict.py):
#   HS2 every dec request 200 and finished; PAIRED 549 request ends per arm with equal prompt lengths;
#   C0  every greedy request (dec 32K, dec 200K, evalset greedy) has identical output tokens in both arms (think reported);
#   G1  decode ms per speculative round N/P <= 0.985 over all paired requests, 95% paired bootstrap upper bound < 1;
#   G2  cold first request (first valid token) at 32K and 200K N/P <= 1.03, evalset prefill time N/P <= 1.02;
#   EQ1 / EQ2 as A0 (greedy b - c <= 1.64 sqrt(b + c), pass(N) >= pass(P) - 8; think pass(N) >= pass(P) - 3).
#   V1 GO when all pass. Production is restored at the end when the driver guard stayed unchanged.
# usage (from $LAB): (setsid bash scratch/v1/q4_v1_478_gate.sh > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/v1gate"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
P="$HOME/qwen4-prod"; FP="$P/bin/astral"; FN="$LAB/runs/q4/bin/astral-q4-9f075d42"; PROD=openclaw-qwen38-next.service
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
CORPUS="$LAB/runs/t17/inputs/corpus.txt"; EV="$LAB/scratch/evalset"
cd "$LAB" || exit 1
python3 -IB - "$P/run.sh" "$Q/prod_env.sh" <<'PY'
import sys
s = open(sys.argv[1]).read()
i = s.index('\nexec ')
open(sys.argv[2], "w").write(s[:i + 1] + 'env | grep -E "^(ASTRAL_|CUDA_MODULE_LOADING=)" | grep -v "^ASTRAL_REQUEST_LOG=" | sort\necho "RL=$ASTRAL_REQUEST_LOG" >&2\n')
PY
bash "$Q/prod_env.sh" > "$Q/prod_env.txt" 2> "$Q/rl.txt"; rm -f "$Q/prod_env.sh"
grep -q -i -E "key|secret|token=" "$Q/prod_env.txt" && { log "unexpected variable names in prod_env.txt"; exit 1; }
RL=$(grep -m1 '^RL=' "$Q/rl.txt" | cut -d= -f2-); rm -f "$Q/rl.txt"
[ -n "$RL" ] && [ -f "$RL" ] || { log "production request log not found"; exit 1; }
for v in $(compgen -v ASTRAL_); do unset "$v"; done
mapfile -t ENVP < "$Q/prod_env.txt"
IQ=$(grep -m1 '^ASTRAL_Q4_EXPERTS_GGUF=' "$Q/prod_env.txt" | cut -d= -f2-)
python3 -IB "$EV/evalset.py" build --family F1,F2,F3,NEG --seeds 0-19 --out "$Q/items.jsonl" > "$Q/build.txt" 2>&1
grep -q e17a51e5c46696164626524c917cf477376d6dba652a4866a0d425a81699628a "$Q/build.txt" || { log "items sha mismatch"; exit 1; }
python3 -IB - "$Q" <<'PY'
import json, sys
q = sys.argv[1]
with open(q + "/items5.jsonl", "w") as o:
    for l in open(q + "/items.jsonl"):
        if json.loads(l)["seed"] < 5: o.write(l)
PY
[ -x "$FP" ] && [ -x "$FN" ] || { log "missing binary"; exit 1; }
grep -q "^ASTRAL_Q4_Q6MMA_PIPE=" "$Q/prod_env.txt" && { log "production already sets ASTRAL_Q4_Q6MMA_PIPE"; exit 1; }
log "P $(sha256sum "$FP" | cut -c1-16); N $(sha256sum "$FN" | cut -c1-16); env $(wc -l < "$Q/prod_env.txt") variables; prod $(systemctl is-active "$PROD")"
t0=$(date +%s); ionice -c3 nice -n 19 cat "$M"/*.safetensors "$D"/*.safetensors "$(dirname "$IQ")"/*.gguf > /dev/null 2>&1; log "page cache: read in $(( $(date +%s) - t0 )) s"
GUARD_BAD=0; STOPPED=0
finish() {
  if [ "$STOPPED" = 1 ] && [ "$GUARD_BAD" = 0 ]; then
    sudo -n /usr/bin/systemctl start "$PROD"; log "prod start rc=$?"
    for _ in $(seq 100); do curl -s -m 3 -o /dev/null -w "%{http_code}" http://127.0.0.1:18343/v1/models 2>/dev/null | grep -q 200 && break; sleep 3; done
    log "production $(systemctl is-active "$PROD"); /v1/models $(curl -s -m 5 -o /dev/null -w "%{http_code}" http://127.0.0.1:18343/v1/models)"
  elif [ "$STOPPED" = 1 ]; then log "guard failed: production left stopped"
  else log "production not stopped ($(systemctl is-active "$PROD"))"; fi
  log "V1GATE_DONE"
}
g() { guard > "$Q/guard_$1.txt" 2>&1 || { GUARD_BAD=1; log "guard rc=3 at $1"; exit 3; }; }
trap finish EXIT
g before
# stop production only while its request log is idle (at least 120 s since the last write; wait up to 15 minutes)
for _ in $(seq 30); do
  idle=$(( $(date +%s) - $(stat -c %Y "$RL" 2>/dev/null || echo 0) )); [ "$idle" -ge 120 ] && break; sleep 30
done
[ "$idle" -ge 120 ] || { log "request log busy (idle $idle s): not stopping production"; exit 1; }
log "request log idle ${idle}s"
sudo -n /usr/bin/systemctl stop "$PROD"; log "prod stop rc=$? ($(systemctl is-active "$PROD"))"; STOPPED=1
for i in $(seq 90); do used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1); [ "$used" -lt 1024 ] && break; sleep 2; done
[ "$used" -lt 1024 ] || { log "GPU busy ($used MiB used)"; exit 1; }
arm() {  # arm
  local a=$1 SP up X=() B="$FP"
  case $a in N) X=(ASTRAL_Q4_Q6MMA_PIPE=1); B="$FN";; esac
  env "${ENVP[@]}" "${X[@]}" ASTRAL_REQUEST_LOG="$Q/reqlog_$a.jsonl" "$B" serve-qwen4 "$M" --draft "$D" --ctx 206848 --tmax 4096 --host 127.0.0.1 --port 8794 --name openclaw/Qwen4-35B-A3B > "$Q/serve_$a.log" 2>&1 &
  SP=$!
  up=1; for _ in $(seq 1 600); do curl -sf -m 3 localhost:8794/v1/models > /dev/null && { up=0; break; }; kill -0 $SP 2>/dev/null || break; sleep 1; done
  if [ $up = 0 ]; then
    log "$a up: $(grep -E 'loaded|proposing' "$Q/serve_$a.log" | cut -c1-200 | tr '\n' ' ')"
    for n in 32768 204800; do
      timeout 3600 python3 -IB scratch/q4_http_dec.py http://localhost:8794 "$CORPUS" $n "v1-r1-$n" "$Q/dec_$a.jsonl" --n 12 --max-tokens 256 >> "$Q/dec.err" 2>&1
      log "$a dec $n rc=$?"
    done
    nice -n 10 python3 -IB "$EV/evalset_run.py" http://localhost:8794 "$Q/items.jsonl" "$Q/eq_greedy_$a.jsonl" --mode greedy --max-tokens 4096 > "$Q/eq_greedy_$a.txt" 2>&1
    log "$a evalset greedy rc=$?: $(grep -c '"grade": "pass"' "$Q/eq_greedy_$a.jsonl") pass of $(wc -l < "$Q/eq_greedy_$a.jsonl")"
    nice -n 10 python3 -IB "$EV/evalset_run.py" http://localhost:8794 "$Q/items5.jsonl" "$Q/eq_think_$a.jsonl" --mode think --max-tokens 4096 > "$Q/eq_think_$a.txt" 2>&1
    log "$a evalset think rc=$?: $(grep -c '"grade": "pass"' "$Q/eq_think_$a.jsonl") pass of $(wc -l < "$Q/eq_think_$a.jsonl")"
  else log "$a: server did not come up: $(tail -2 "$Q/serve_$a.log" | cut -c1-300 | tr '\n' ' ')"; fi
  kill $SP 2>/dev/null; wait $SP 2>/dev/null
  g "$a"
}
arm P; arm N
g after
python3 -IB "$LAB/scratch/v1/q4_v1_478_gate_verdict.py" "$Q" > "$Q/verdict.txt" 2>&1
log "verdict: $(grep -E '^(HS2|PAIRED|C0|G1|G2|EQ|V1|CLASS|DEC)' "$Q/verdict.txt" | tr '\n' '|' | cut -c1-2400)"

#!/usr/bin/env bash
# v3.0.476 A0 (user go 2026-12-18 after v3.0.475): does the single-text acceptance jump of the dig (greedy spec on doc_8192:
# P 1.88, F 2.25, H 3.28 tokens per round) hold on the standard set? Diagnostic, not a deploy gate. Production binary for both arms:
#   P  the production run.sh environment (v3.0.465)
#   H  P + ASTRAL_Q4_PF_F16S=0 + ASTRAL_Q4_HC_Q8=1 (HC dz / inject through the generic q8 GEMV; HC_Q8 refuses PF_F16S=1).
#      No separate F arm: HX38 / HX39 measured PF_F16S on 444 paired spec requests (rounds 0.9963 on identical outputs, ms/token
#      1.0018) and decode launches never reach the 16-bit streams, so PF_F16S alone is taken as acceptance-neutral.
# One round per arm (the HX54b round 1 without round 2): q4_http_dec.py at 32768 and 204800 tokens (12 greedy questions each,
# max_tokens 256), evalset.py F1,F2,F3,NEG seeds 0-19 greedy (420 items) and think seeds 0-4 (105 items), max_tokens 4096, with
# the server request log. Declared before the run:
#   ACC1 content held fixed: spec requests whose output tokens are identical in both arms (at least 20): rounds H/P <= 0.97;
#   ACC2 all paired spec requests: tokens per round H/P >= 1.03 and decode ms per output token H/P <= 0.97;
#   A0 CONFIRMED on ACC1 + ACC2; REFUTED when rounds H/P on identical outputs > 0.99 and tokens per round H/P < 1.01 (all paired);
#      otherwise INCONCLUSIVE. Per class (dec 32K, dec 200K, greedy, think) the same numbers are reported.
#   EQ1 / EQ2 as HX54b (greedy: b - c <= 1.64 sqrt(b + c) and pass(H) >= pass(P) - 8; think: pass(H) >= pass(P) - 3), reported as the
#      quality baseline of an HC Q8 change (S1), not a deploy decision; HS2 every dec request 200 and finished.
# Production is restored at the end when the driver guard stayed unchanged.
# usage (from $LAB): (setsid bash scratch/dig/q4_a0_476.sh > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/a0_476"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
P="$HOME/qwen4-prod"; F="$P/bin/astral"; PROD=openclaw-qwen38-next.service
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
log "binary $(sha256sum "$F" | cut -c1-16); env $(wc -l < "$Q/prod_env.txt") variables; prod $(systemctl is-active "$PROD")"
t0=$(date +%s); ionice -c3 nice -n 19 cat "$M"/*.safetensors "$D"/*.safetensors "$(dirname "$IQ")"/*.gguf > /dev/null 2>&1; log "page cache: read in $(( $(date +%s) - t0 )) s"
GUARD_BAD=0; STOPPED=0
finish() {
  if [ "$STOPPED" = 1 ] && [ "$GUARD_BAD" = 0 ]; then
    sudo -n /usr/bin/systemctl start "$PROD"; log "prod start rc=$?"
    for _ in $(seq 100); do curl -s -m 3 -o /dev/null -w "%{http_code}" http://127.0.0.1:18343/v1/models 2>/dev/null | grep -q 200 && break; sleep 3; done
    log "production $(systemctl is-active "$PROD"); /v1/models $(curl -s -m 5 -o /dev/null -w "%{http_code}" http://127.0.0.1:18343/v1/models)"
  elif [ "$STOPPED" = 1 ]; then log "guard failed: production left stopped"
  else log "production not stopped ($(systemctl is-active "$PROD"))"; fi
  log "A0_476_DONE"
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
  local a=$1 SP up X=()
  case $a in H) X=(ASTRAL_Q4_PF_F16S=0 ASTRAL_Q4_HC_Q8=1);; esac
  env "${ENVP[@]}" "${X[@]}" ASTRAL_REQUEST_LOG="$Q/reqlog_$a.jsonl" "$F" serve-qwen4 "$M" --draft "$D" --ctx 206848 --tmax 4096 --host 127.0.0.1 --port 8794 --name openclaw/Qwen4-35B-A3B > "$Q/serve_$a.log" 2>&1 &
  SP=$!
  up=1; for _ in $(seq 1 600); do curl -sf -m 3 localhost:8794/v1/models > /dev/null && { up=0; break; }; kill -0 $SP 2>/dev/null || break; sleep 1; done
  if [ $up = 0 ]; then
    log "$a up: $(grep -E 'loaded|proposing' "$Q/serve_$a.log" | cut -c1-200 | tr '\n' ' ')"
    for n in 32768 204800; do
      timeout 3600 python3 -IB scratch/q4_http_dec.py http://localhost:8794 "$CORPUS" $n "a0-r1-$n" "$Q/dec_$a.jsonl" --n 12 --max-tokens 256 >> "$Q/dec.err" 2>&1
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
arm P; arm H
g after
python3 -IB "$LAB/scratch/dig/q4_a0_476_verdict.py" "$Q" > "$Q/verdict.txt" 2>&1
log "verdict: $(grep -E '^(HS2|ACC|EQ|A0|CLASS|DEC)' "$Q/verdict.txt" | tr '\n' '|' | cut -c1-2400)"

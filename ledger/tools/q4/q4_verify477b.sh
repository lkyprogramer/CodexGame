#!/usr/bin/env bash
# v3.0.477 part 2 (same user go, inside the ~10 minute stop it approved): the distinct routed experts per visit of each verify width
# (qwen4-prof with ASTRAL_Q4_ROUTE_LOG=1, the last launch of each width; the log adds graph nodes, so this run is not timed), to
# turn the verify-width expert time of part 1 into bytes. Production binary and environment, doc_8192, draft attached, decode 256 as in part 1 (the same anchor and drafts), 8 reps.
# usage (from $LAB): (setsid bash scratch/dig/q4_verify477b.sh > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/verify477b"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
P="$HOME/qwen4-prod"; F="$P/bin/astral"; PROD=openclaw-qwen38-next.service
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
S="$LAB/scratch/dig"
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
cp "$S/ktrace.so" "$LAB/runs/q4/dig475c/doc_8192.ids" "$Q/" || exit 1
log "binary $(sha256sum "$F" | cut -c1-16); ktrace $(sha256sum "$Q/ktrace.so" | cut -c1-16); env $(wc -l < "$Q/prod_env.txt") variables; prod $(systemctl is-active "$PROD")"
t0=$(date +%s); ionice -c3 nice -n 19 cat "$M"/*.safetensors "$D"/*.safetensors "$(dirname "$IQ")"/*.gguf > /dev/null 2>&1; log "page cache: read in $(( $(date +%s) - t0 )) s"
GUARD_BAD=0; STOPPED=0
restore() {
  if [ "$STOPPED" = 1 ] && [ "$GUARD_BAD" = 0 ]; then
    sudo -n /usr/bin/systemctl start "$PROD"; log "prod start rc=$?"; STOPPED=0
    for _ in $(seq 100); do curl -s -m 3 -o /dev/null -w "%{http_code}" http://127.0.0.1:18343/v1/models 2>/dev/null | grep -q 200 && break; sleep 3; done
    log "production $(systemctl is-active "$PROD"); /v1/models $(curl -s -m 5 -o /dev/null -w "%{http_code}" http://127.0.0.1:18343/v1/models)"
  elif [ "$STOPPED" = 1 ]; then log "guard failed: production left stopped"; fi
}
finish() { restore; log "VERIFY477B_DONE"; }
g() { guard > "$Q/guard_$1.txt" 2>&1 || { GUARD_BAD=1; log "guard rc=3 at $1"; exit 3; }; }
trap finish EXIT
g before
for _ in $(seq 30); do
  idle=$(( $(date +%s) - $(stat -c %Y "$RL" 2>/dev/null || echo 0) )); [ "$idle" -ge 120 ] && break; sleep 30
done
[ "$idle" -ge 120 ] || { log "request log busy (idle $idle s): not stopping production"; exit 1; }
log "request log idle ${idle}s"
sudo -n /usr/bin/systemctl stop "$PROD"; log "prod stop rc=$? ($(systemctl is-active "$PROD"))"; STOPPED=1
for i in $(seq 90); do used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1); [ "$used" -lt 1024 ] && break; sleep 2; done
[ "$used" -lt 1024 ] || { log "GPU busy ($used MiB used)"; exit 1; }
run() {  # name, extra env...
  local s=$1; shift
  env "${ENVP[@]}" ASTRAL_PROF_VERIFY=greedy "$@" timeout 900 "$F" qwen4-prof "$M" "$Q/$s" --capacity 206848 --tmax 4096 --decode 256 --verify 1,2,4,8 --reps 8 --gap-ms 300 --draft "$D" @"$Q/doc_8192.ids" > "$Q/$s.log" 2>&1
  log "$s rc=$?: $(grep -E '^qwen4-prof: [0-9]+ phases|rror' "$Q/$s.log" | tail -1 | cut -c1-200)"; g "$s"
}
run R ASTRAL_Q4_ROUTE_LOG=1
g after
restore
python3 -IB - "$Q" <<'PY' > "$Q/experts.txt" 2>&1
import json, sys
d = json.load(open(sys.argv[1] + "/R.json"))
for p in d["phases"]:
    if p["name"].startswith("verify_") and p.get("experts"):
        v = p["experts"]["per_visit"]
        print(p["name"], "distinct experts summed over %d visits: %d (%.2f per visit)" % (len(v), p["experts"]["sum"], p["experts"]["sum"] / len(v)))
PY
log "experts: $(tr '\n' '|' < "$Q/experts.txt")"

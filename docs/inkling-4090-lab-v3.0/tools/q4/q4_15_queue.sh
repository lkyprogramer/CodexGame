#!/usr/bin/env bash
# Queue 2026-12-07d (v3.0.233; 2026-12-07b stopped at its build step, 2026-12-07c failed G0 on compile errors, see the card): Q4-15 serve-qwen4 (contract: docs/07_tasks.md, card "Q4 plain milestone", Q4-15 G0-G7).
# One GPU job at a time: the GPU must be idle before each server, guard runs before and after each; nvidia-smi
# samples memory every 100 ms while a server runs. Servers run P0 with the default flags (CUDA_MODULE_LOADING=EAGER,
# ASTRAL_* unset) and log receipts to ASTRAL_REQUEST_LOG.
#   B  q4_15_build.sh: fork $2 -> runs/q4/bin/astral-q4-<8>; build, clippy, fmt, astral-api and qwen4 model tests
#   K  selftest
#   A  serve-qwen4 --draft D --ctx 8192 (127.0.0.1:8031); q4_15_e2e.py A; q4_15_oracle.py on its ids (G1)
#   N  serve-qwen4 --no-draft --ctx 24576 (127.0.0.1:8032); q4_15_e2e.py B on a 20,000-token prompt (e3_12k repeated)
#   V  q4_15_check.py against queue 2026-12-07a's S runs (same session code at 345c1629); the verdict is its alone
# Needs queue 2026-12-07a finished (its S runs and prompt ids are the references).
# usage (from $LAB): setsid bash scratch/queue_20261207d.sh <package commit> <fork commit, full>
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/queue_20261207d"; [ -e "$Q" ] && { echo "queue dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; FC=${2:?fork commit}
F="$LAB/runs/q4/bin/astral-q4-${FC:0:8}"; Q7A="$LAB/runs/queue_20261207a"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
PY="$LAB/venv-convert/bin/python"; S="$LAB/scratch"
cd "$LAB" || exit 1
grep -q "^.* RESULT " "$Q7A/STATUS" 2>/dev/null || { log "queue 2026-12-07a has no RESULT"; log "RESULT not run"; exit 1; }
for x in "$S/q4_15_build.sh" "$S/q4_15_e2e.py" "$S/q4_15_oracle.py" "$S/q4_15_check.py" "$S/q4_15_fixtures.json" "$D/config.json" \
         "$M/tokenizer-compat/tokenizer.json" "$M/tokenizer-compat/chat_template.jinja" "$Q7A/e3_12k.ids"; do
  [ -s "$x" ] || { log "missing $x"; log "RESULT not run"; exit 1; }
done
for p in a1 a2 a3 l; do
  for k in 1 2 3 4 5; do [ -s "$Q7A/S_${p}_on_r$k.json" ] || { log "missing S_${p}_on_r$k.json"; log "RESULT not run"; exit 1; }; done
  cp "$Q7A/$p.ids" "$Q/$p.ids" || { log "ids copy failed"; log "RESULT not run"; exit 1; }
done
"$PY" -I -c 'import sys; v = open(sys.argv[1]).read().split(); print(" ".join((v * 2)[:20000]))' "$Q7A/e3_12k.ids" > "$Q/long20k.ids"
[ "$(wc -w < "$Q/long20k.ids")" = 20000 ] || { log "long prompt not built"; log "RESULT not run"; exit 1; }
log "package $PC; fork $FC; checker $(sha256sum "$S/q4_15_check.py" | cut -c1-16); fixtures $(sha256sum "$S/q4_15_fixtures.json" | cut -c1-16)"
# safe_io.sh refuses while any queue script runs, this one included: the build is this queue's first step, so it
# checks instead that no other queue script runs.
# (By session: this queue was started with setsid, and its own subshells share its session and command line.)
mysid=$(ps -o sid= -p $$ | tr -d ' '); other=0
for p in $(pgrep -f '^bash scratch/queue_2026120[0-9]'); do
  sid=$(ps -o sid= -p "$p" 2>/dev/null | tr -d ' ')
  [ -z "$sid" ] || [ "$sid" = "$mysid" ] || other=1
done
[ "$other" = 0 ] || { log "another queue is running"; log "RESULT not run"; exit 1; }
Q4_BUILD_IN_QUEUE=1 bash "$S/q4_15_build.sh" "$FC" "$Q" > "$Q/build.out" 2>&1; brc=$?
log "B rc=$brc $(tr '\n' ' ' < "$Q/build.txt" 2>/dev/null)"
[ -x "$F" ] || { log "no binary $F"; log "RESULT FAIL build"; exit 1; }
log "binary $(sha256sum "$F" | cut -c1-16)"
export CUDA_MODULE_LOADING=EAGER
unset ASTRAL_SHARED_ROWS ASTRAL_STATE_COMMIT ASTRAL_GPU_GREEDY ASTRAL_MOE_GROUP ASTRAL_MOE_SORT ASTRAL_P1_PREFILL ASTRAL_HC_TILE ASTRAL_REQUEST_LOG
g() { guard > "$Q/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
idle() {  # waits up to 60 s for a stopped server's memory to go
  local used i
  for i in $(seq 1 30); do
    used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
    [ "$used" -lt 1024 ] && return 0
    sleep 2
  done
  log "$1: GPU busy ($used MiB)"; log "RESULT not run"; exit 1
}
g before
idle K
timeout 600 "$F" selftest > "$Q/K_selftest.log" 2>&1; log "K selftest rc=$?: $(tail -1 "$Q/K_selftest.log")"
g K
SP=""; MS=""
start() {  # stem, port, serve-qwen4 options...
  local stem=$1 port=$2 i; shift 2
  idle "$stem"
  nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -lms 100 > "$Q/$stem.mem" 2>/dev/null &
  MS=$!
  ASTRAL_REQUEST_LOG="$Q/$stem.reqlog.jsonl" "$F" serve-qwen4 "$M" "$@" --host 127.0.0.1 --port "$port" > "$Q/$stem.server.log" 2>&1 &
  SP=$!
  for i in $(seq 1 150); do
    curl -sf "http://127.0.0.1:$port/health" > /dev/null && { log "$stem up after $((i * 2)) s: $(grep -m1 'serving' "$Q/$stem.server.log")"; return 0; }
    kill -0 "$SP" 2>/dev/null || break
    sleep 2
  done
  log "$stem did not come up: $(tail -1 "$Q/$stem.server.log")"; return 1
}
stop() {  # stem
  kill "$SP" 2>/dev/null; wait "$SP" 2>/dev/null
  kill "$MS" 2>/dev/null; wait "$MS" 2>/dev/null
  log "$1 stopped; peak $(sort -n "$Q/$1.mem" | tail -1) MiB"
  sleep 3; g "$1"
}
if start A 8031 --draft "$D" --ctx 8192; then
  timeout 3600 "$PY" -I "$S/q4_15_e2e.py" A --base http://127.0.0.1:8031 --log "$Q/A.reqlog.jsonl" --ids "$Q" --fixtures "$S/q4_15_fixtures.json" --block 8 --out "$Q/A.json" > "$Q/A.out" 2>&1
  log "A e2e rc=$?: $(tail -1 "$Q/A.out")"
fi
stop A
nice -n 10 "$PY" -I "$S/q4_15_oracle.py" "$M" "$S/q4_15_fixtures.json" "$Q/A.json" "$Q/g1.json" > "$Q/g1.out" 2>&1
log "G1 oracle rc=$?: $(tail -1 "$Q/g1.out")"
if start N 8032 --no-draft --ctx 24576; then
  timeout 3600 "$PY" -I "$S/q4_15_e2e.py" B --base http://127.0.0.1:8032 --log "$Q/N.reqlog.jsonl" --ids "$Q" --long "$Q/long20k.ids" --out "$Q/B.json" > "$Q/B.out" 2>&1
  log "B e2e rc=$?: $(tail -1 "$Q/B.out")"
fi
stop N
nice -n 10 "$PY" -I "$S/q4_15_check.py" "$Q" --cli "$Q7A" --out "$Q/q15.json" > "$Q/q15.out" 2>&1; cc=$?
V=$(tail -1 "$Q/q15.out"); case "$V" in PASS|FAIL) ;; *) V=FAIL ;; esac
sync
log "Q4-15 strict check rc=$cc: $V"
g after
log "RESULT Q4-15 serve-qwen4 verdict $V"
log "QUEUE_DONE"

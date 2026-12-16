#!/usr/bin/env bash
# pi acceptance collection (v3.0.453). A lab server (prod run.sh with binary astral-q4-e9619d07, port 18344, its own request log and
# ASTRAL_REQUEST_LOG_ROUNDS=1) serves scripted pi 1.10.0 sessions on public fixtures (pa_fixtures.py, CPython 3.11 stdlib sources):
#   tier A (~32K) twice, thinking high (pi's default) and xhigh: A1 type hints (edit), A2 new CLI + tests, A3 scout subagent and
#     symbols.json (tool JSON), A4 refactor and show the code (rewrite);
#   tier B (128-200K), thinking high: B1 read the email package completely, B2 read the http package, B3 type hints at that
#     length, B4 new module + self-test, B5 scout subagent lookup.
# The whole set runs REPS times (default 1) against one server start, each in fresh fixture dirs; task names <group>.<n>.r<rep>.
# Each task is one pi -p call (later ones -c, the same session); checks run after each tier. Prod stays stopped; driver guard
# before and after; the server is stopped by its PID. Analysis is offline (pa_analyze.py).
# v3: a third argument names the pi wrapper in ~/pi/bin (default pi-pa; pi-pa-s sends the release sampling, pa_pi_sampled.py).
# v4 (v3.0.455, P0 A/B): a fourth argument sets ASTRAL_Q4_LOOKUP on the lab server (0: off), a fifth the tiers (ab, a or b) and a
# sixth the binary's tag (default 009a130a, fork 009a130 with the lookup switch).
# usage (from $LAB): (setsid bash scratch/q4_pa_run_v4.sh <tag> [reps] [pi wrapper] [lookup n|0] [tiers] [bin tag] > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
cd "$LAB" || exit 1
TAG=${1:?tag}; REPS=${2:-1}; PIW=${3:-pi-pa}; LK=${4:-0}; TIERS=${5:-ab}; BT=${6:-009a130a}; O="$LAB/runs/q4/pa/$TAG"; W="$HOME/pi/work/pa_$TAG"; PORT=18344
mkdir -p "$O" || exit 1
L="$O/run.txt"; log() { echo "$(date +%T) $*" >> "$L"; }
G="$HOME/inkling-lab-v3/pkg/tools/driver_guard.sh"; GB="$HOME/inkling-lab-v3/evidence/driver-baseline.txt"
bash "$G" check "$GB" > "$O/guard_pre.txt" 2>&1; rc=$?; log "guard pre rc=$rc"; [ $rc = 0 ] || exit 3
systemctl is-active --quiet openclaw-qwen38-next.service && { log "prod is active: not running"; exit 1; }
[ "$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)" -lt 1000 ] || { log "GPU in use: not running"; exit 1; }
for rep in $(seq 1 $REPS); do python3 -IB scratch/pa_fixtures.py "$W/r$rep" $PORT >> "$O/fixtures.txt" 2>&1 || { log "fixtures failed"; exit 1; }; done
export PABIN="$LAB/runs/q4/bin/astral-q4-$BT" PALOG="$O/requests.jsonl"
[ -x "$PABIN" ] || { log "no binary $PABIN"; exit 1; }
case "$LK" in 0) LKX="" ;; [2-9]|[1-5][0-9]|6[0-4]) LKX=" ASTRAL_Q4_LOOKUP=$LK" ;; *) log "lookup $LK: 0 or 2..64"; exit 1 ;; esac
log "lookup $LK tiers $TIERS bin $BT"
sed -e 's#^export ASTRAL_REQUEST_LOG="$P/logs/requests.jsonl"$#export ASTRAL_REQUEST_LOG="$PALOG" ASTRAL_REQUEST_LOG_ROUNDS=1'"$LKX"'#' \
    -e 's#^exec "$P/bin/astral" serve-qwen4 \(.*\) --port 18343 #exec "$PABIN" serve-qwen4 \1 --port 18344 #' "$HOME/qwen4-prod/run.sh" > "$O/serve.sh"
[ "$(grep -c '^export ASTRAL_REQUEST_LOG="$PALOG" ASTRAL_REQUEST_LOG_ROUNDS=1'"$LKX"'$' "$O/serve.sh")" = 1 ] && [ "$(grep -c '^exec "$PABIN" serve-qwen4 .* --port 18344 ' "$O/serve.sh")" = 1 ] \
  || { log "serve.sh edits missing"; exit 1; }
diff "$HOME/qwen4-prod/run.sh" "$O/serve.sh" > "$O/serve_diff.txt"
echo "bin $(sha256sum "$PABIN" | cut -c1-16) prod $(sha256sum "$HOME/qwen4-prod/bin/astral" | cut -c1-16)" >> "$O/serve_diff.txt"
sh "$O/serve.sh" > "$O/serve.txt" 2>&1 &
SPID=$!
trap 'kill $SPID 2>/dev/null; wait $SPID 2>/dev/null' EXIT
log "server pid $SPID"
ok=0
for i in $(seq 1 180); do
  kill -0 $SPID 2>/dev/null || { log "server exited"; exit 1; }
  [ "$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:$PORT/v1/models)" = 200 ] && { ok=1; break; }
  sleep 5
done
[ $ok = 1 ] || { log "server not ready"; exit 1; }
log "server ready, $(nvidia-smi --query-gpu=memory.used --format=csv,noheader | head -1)"
PI="$HOME/pi/bin/$PIW"; [ -x "$PI" ] || { log "no pi wrapper $PI"; exit 1; }; log "pi wrapper $PIW"
task() {  # <name> <dir> <thinking> <timeout s> <continue 0/1> <prompt>
  local n=$1 d=$2 th=$3 to=$4 c=$5 p=$6 n0 t0 rc
  n0=$(grep -c '"request_end"' "$PALOG" 2>/dev/null); t0=$(date +%s.%N)
  if [ "$c" = 1 ]; then (cd "$d" && timeout "$to" "$PI" -p -c -nc -na --thinking "$th" --session-dir "$d/.sessions" "$p" > "$O/out_$n.txt" 2>&1); rc=$?
  else (cd "$d" && timeout "$to" "$PI" -p -nc -na --thinking "$th" --session-dir "$d/.sessions" "$p" > "$O/out_$n.txt" 2>&1); rc=$?; fi
  echo "$n rc=$rc wall=$(python3 -c "import time; print(round(time.time() - $t0, 1))") requests=$(( $(grep -c '"request_end"' "$PALOG" 2>/dev/null) - ${n0:-0} ))" >> "$O/tasks.txt"
  log "task $n rc=$rc"
}
chk() {  # <name> <dir> <command...>
  local n=$1 d=$2; shift 2
  (cd "$d" && timeout 120 "$@" > "$O/chk_$n.txt" 2>&1); echo "check $n rc=$? $(tail -n 1 "$O/chk_$n.txt" | cut -c1-120)" >> "$O/tasks.txt"
}
A1='Add type hints to every function and method signature in textwrap.py (parameters and return types) without changing any behavior or docstrings. Use the edit tool. Then run python3 test_small.py and make sure it prints ok.'
A2='Create a new file wrapcli.py: a command-line tool that reads text from stdin and prints it wrapped with the local textwrap module, with options --width (default 70), --indent (a prefix for every output line) and --dedent (dedent the input first). Add unittest tests in test_wrapcli.py that run it through subprocess, and run them until they pass.'
A3='Use the subagent tool with the scout agent to list every top-level function and class defined in shlex.py and fnmatch.py with its line number. Then write the combined result to symbols.json as a JSON array of objects with the keys file, name, kind (function or class) and line, and run python3 check_symbols.py until it prints ok.'
A4='Refactor fnmatch.translate: move the handling of [ character classes into a new private helper function _translate_class, without changing behavior. Run python3 test_small.py to confirm it still prints ok, then show me the final version of both functions.'
for rep in $(seq 1 $REPS); do
for th in high xhigh; do
  case "$TIERS" in *a*) ;; *) break ;; esac
  d="$W/r$rep/a_$th"; s=r$rep
  task a_$th.1.$s "$d" $th 1800 0 "$A1"; task a_$th.2.$s "$d" $th 1800 1 "$A2"; task a_$th.3.$s "$d" $th 1800 1 "$A3"
  chk a_$th.sym.$s "$d" python3 -B check_symbols.py
  task a_$th.4.$s "$d" $th 1800 1 "$A4"
  chk a_$th.small.$s "$d" python3 -B test_small.py; chk a_$th.cli.$s "$d" python3 -B -m unittest -q test_wrapcli
done
case "$TIERS" in *b*) ;; *) continue ;; esac
d="$W/r$rep/b"; s=r$rep
task b.1.$s "$d" high 3600 0 'Read every .py file under ./email (including ./email/mime) completely: call the read tool on each file, repeatedly with increasing offsets until you reach its end, and do not skip any part. Then give a 10-line overview of how a raw message is parsed into an EmailMessage object.'
task b.2.$s "$d" high 2400 1 'Now read every .py file under ./http completely in the same way. Then explain in 5 lines how http.client reads a chunked response body.'
task b.3.$s "$d" high 1800 1 'In email/quoprimime.py, add type hints to every public function signature without changing behavior. Then run python3 check_b.py and make sure it prints ok.'
task b.4.$s "$d" high 1800 1 'Write a new module eml_stats.py that walks a directory of .eml files, parses each with the local email package (policy.default), and prints a count of each top-level content type and the total number of attachments. Give it a --selftest mode that writes two generated messages to a temporary directory and checks the counts, and run it.'
task b.5.$s "$d" high 1800 1 'Use the subagent tool with the scout agent to find every place in http/client.py that raises IncompleteRead, and answer with the line numbers and the method each one is in.'
chk b.check.$s "$d" python3 -B check_b.py; chk b.stats.$s "$d" python3 -B eml_stats.py --selftest
done
kill $SPID; wait $SPID 2>/dev/null; trap - EXIT
log "server stopped, $(nvidia-smi --query-gpu=memory.used --format=csv,noheader | head -1)"
bash "$G" check "$GB" > "$O/guard_post.txt" 2>&1; log "guard post rc=$?"
log "PA_RUN_DONE"

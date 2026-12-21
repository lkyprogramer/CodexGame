#!/usr/bin/env bash
# v3.0.487 V2 stage 0 (user go 2026-12-21): build the Pi replay set for the fixed-seed server gate. Scripted pi 1.10.0 sessions on
# the public CPython fixtures (pa_fixtures.py) run against production through the capture gateway (127.0.0.1:18343, production
# keeps running) with the Mac's defaults: thinking xhigh, the release sampling (agent dir copied from agent-pa-s), output limit
# 32,768, context 204,800. Tier A twice and tier B once, all xhigh. Then the captured pi requests of that window are restored
# into runs/q4/v2s0/replay_set.jsonl (stays on the 4090), and the first requests are replayed twice straight to the engine with
# fixed seeds to see whether a seed reproduces the same deltas. Waits for stage 1 to end first (one GPU job at a time).
# usage (from $LAB): (setsid bash scratch/v2/v2_stage0.sh > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
cd "$LAB" || exit 1
O="$LAB/scratch/v2"; R="$LAB/runs/q4/v2s0"; W="$HOME/pi/work/v2s0"
[ -e "$R" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$R"; echo $$ > "$O/pid0"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$R/STATUS"; }
g() { guard > "$R/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
trap 'log STAGE0_DONE' EXIT
for _ in $(seq 240); do kill -0 "$(cat "$O/pid")" 2>/dev/null || break; sleep 15; done
kill -0 "$(cat "$O/pid")" 2>/dev/null && { log "stage 1 still running: stop"; exit 1; }
g before
systemctl is-active --quiet openclaw-qwen38-next.service || { log "production not active: stop"; exit 1; }
# agent dir: agent-pa-s (release sampling) pointed at the gateway, default thinking xhigh
rm -rf "$HOME/pi/agent-v2"; cp -a "$HOME/pi/agent-pa-s" "$HOME/pi/agent-v2"
python3 -IB - "$HOME/pi/agent-v2" <<'PY'
import json, sys
d = sys.argv[1]
m = json.load(open(d + "/models.json"))
m["providers"]["qwen4-lab"]["baseUrl"] = "http://127.0.0.1:18343/v1"
json.dump(m, open(d + "/models.json", "w"), indent=2)
s = json.load(open(d + "/settings.json"))
s["defaultThinkingLevel"] = "xhigh"
json.dump(s, open(d + "/settings.json", "w"), indent=2)
md = m["providers"]["qwen4-lab"]["models"][0]
print("agent-v2", m["providers"]["qwen4-lab"]["baseUrl"], md["contextWindow"], md["maxTokens"], json.dumps(md.get("thinkingLevelMap")), json.dumps(md.get("samplingParams")))
PY
printf '#!/bin/sh\n# pi 1.10.0 against production through the capture gateway (V2 stage 0, v3.0.487)\nexport PATH="$HOME/pi/node/bin:$PATH" PI_CODING_AGENT_DIR="$HOME/pi/agent-v2" PI_OFFLINE=1\nexec "$HOME/pi/agent-pkg/node_modules/.bin/pi" "$@"\n' > "$HOME/pi/bin/pi-v2"
chmod +x "$HOME/pi/bin/pi-v2"; PI="$HOME/pi/bin/pi-v2"
for rep in 1 2; do python3 -IB scratch/pa_fixtures.py "$W/r$rep" 18344 >> "$R/fixtures.txt" 2>&1 || { log "fixtures failed"; exit 1; }; done
task() {  # <name> <dir> <timeout s> <continue 0/1> <prompt>
  local n=$1 d=$2 to=$3 c=$4 p=$5 t0 rc
  t0=$(date +%s.%N)
  if [ "$c" = 1 ]; then (cd "$d" && timeout "$to" "$PI" -p -c -nc -na --thinking xhigh --session-dir "$d/.sessions" "$p" > "$R/out_$n.txt" 2>&1); rc=$?
  else (cd "$d" && timeout "$to" "$PI" -p -nc -na --thinking xhigh --session-dir "$d/.sessions" "$p" > "$R/out_$n.txt" 2>&1); rc=$?; fi
  echo "$n rc=$rc wall=$(python3 -c "import time; print(round(time.time() - $t0, 1))")" >> "$R/tasks.txt"
}
chk() {  # <name> <dir> <command...>
  local n=$1 d=$2; shift 2
  (cd "$d" && timeout 120 "$@" > "$R/chk_$n.txt" 2>&1); echo "check $n rc=$? $(tail -n 1 "$R/chk_$n.txt" | cut -c1-120)" >> "$R/tasks.txt"
}
A1='Add type hints to every function and method signature in textwrap.py (parameters and return types) without changing any behavior or docstrings. Use the edit tool. Then run python3 test_small.py and make sure it prints ok.'
A2='Create a new file wrapcli.py: a command-line tool that reads text from stdin and prints it wrapped with the local textwrap module, with options --width (default 70), --indent (a prefix for every output line) and --dedent (dedent the input first). Add unittest tests in test_wrapcli.py that run it through subprocess, and run them until they pass.'
A3='Use the subagent tool with the scout agent to list every top-level function and class defined in shlex.py and fnmatch.py with its line number. Then write the combined result to symbols.json as a JSON array of objects with the keys file, name, kind (function or class) and line, and run python3 check_symbols.py until it prints ok.'
A4='Refactor fnmatch.translate: move the handling of [ character classes into a new private helper function _translate_class, without changing behavior. Run python3 test_small.py to confirm it still prints ok, then show me the final version of both functions.'
T0=$(date +%s.%N); log "tasks start"
for rep in 1 2; do
  d="$W/r$rep/a_xhigh"; s=r$rep
  task a.1.$s "$d" 1800 0 "$A1"; task a.2.$s "$d" 1800 1 "$A2"; task a.3.$s "$d" 1800 1 "$A3"
  chk a.sym.$s "$d" python3 -B check_symbols.py
  task a.4.$s "$d" 1800 1 "$A4"
  chk a.small.$s "$d" python3 -B test_small.py; chk a.cli.$s "$d" python3 -B -m unittest -q test_wrapcli
done
d="$W/r1/b"; s=r1
task b.1.$s "$d" 3600 0 'Read every .py file under ./email (including ./email/mime) completely: call the read tool on each file, repeatedly with increasing offsets until you reach its end, and do not skip any part. Then give a 10-line overview of how a raw message is parsed into an EmailMessage object.'
task b.2.$s "$d" 2400 1 'Now read every .py file under ./http completely in the same way. Then explain in 5 lines how http.client reads a chunked response body.'
task b.3.$s "$d" 1800 1 'In email/quoprimime.py, add type hints to every public function signature without changing behavior. Then run python3 check_b.py and make sure it prints ok.'
task b.4.$s "$d" 1800 1 'Write a new module eml_stats.py that walks a directory of .eml files, parses each with the local email package (policy.default), and prints a count of each top-level content type and the total number of attachments. Give it a --selftest mode that writes two generated messages to a temporary directory and checks the counts, and run it.'
task b.5.$s "$d" 1800 1 'Use the subagent tool with the scout agent to find every place in http/client.py that raises IncompleteRead, and answer with the line numbers and the method each one is in.'
chk b.check.$s "$d" python3 -B check_b.py; chk b.stats.$s "$d" python3 -B eml_stats.py --selftest
T1=$(date +%s.%N); log "tasks end $(grep -c ' rc=0' "$R/tasks.txt") rc=0 lines of $(wc -l < "$R/tasks.txt")"
sleep 5
python3 -IB "$O/q4_v2_487_replay.py" build "$HOME/capture" "$T0" "$T1" "$R/replay_set.jsonl" > "$R/build.txt" 2>&1; log "build rc=$? $(cat "$R/build.txt")"
# seed check: the first 6 requests twice, straight to the engine (not captured)
for k in 1 2; do python3 -IB "$O/q4_v2_487_replay.py" run "$R/replay_set.jsonl" http://127.0.0.1:18345 "$R/seed_$k.jsonl" --first 6 --seed 487000; log "seed run $k rc=$?"; done
python3 -IB "$O/q4_v2_487_replay.py" same "$R/seed_1.jsonl" "$R/seed_2.jsonl" > "$R/seed_same.txt" 2>&1; log "seed check $(cat "$R/seed_same.txt")"
g after

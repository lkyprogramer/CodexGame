#!/usr/bin/env bash
# Q4-25 HTTP gate (v3.0.462): q4_hp_http.sh (v3.0.461) with the scheduler on (EXTRA default: the host tier and ASTRAL_SCHED=1)
# and two Codex steps more: X3, a session whose agent spawns a subagent (spawn_agent; x-openai-subagent: thread_spawn) to read a
# nonce file, run at the same time as the pi step p4 (requests of both classes compete for the engine); X4, codex exec review of
# an uncommitted change in a small git repository (x-openai-subagent: review). The lab request log records each request's
# x-openai-subagent value (request_prompt), its class and the times it gave way (request_end, request_yield).
# steps.txt: rc, wall time and request range per step (X3 and p4 overlap); http_sum.py and sched_http_sum.py read the answers,
# the checks and the request log. Production is stopped around it and started again (left stopped if the driver guard fails).
# v3.0.464: PI_WRAP names the pi wrapper in ~/pi/bin (default pi-pa-s, which sends the release sampling; pi-pa sends no sampling
# fields, so the server's default decides).
# usage (from $LAB): (setsid bash scratch/sched/q4_sched_http.sh <binary> <out dir, absolute> [EXTRA ...] > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
cd "$LAB" || exit 1
B=${1:?binary}; O=${2:?out dir}; shift 2; EXTRA=${*:-ASTRAL_Q4_HOST_PARK=30720 ASTRAL_Q4_DROP_LOAD_CACHE=1 ASTRAL_SCHED=1}
mkdir -p "$O"; G="$O/http.txt"; S="$O/steps.txt"; LOGF="$O/requests.jsonl"
log() { echo "$(date +%T) $*" >> "$G"; }
CODEX=$LAB/tools-ext/codex-0.178.0-alpha.5/bin/codex-x86_64-unknown-linux-musl
export PATH=$LAB/tools-ext/codex-0.178.0-alpha.5/path:$PATH
PI=$HOME/pi/bin/${PI_WRAP:-pi-pa-s}; W=$HOME/pi/work/sched_http_$(basename "$O"); D=$W/b
{ [ -x "$B" ] && [ -x "$CODEX" ] && [ -x "$PI" ]; } || { log "missing binary, codex or pi"; exit 1; }
[ -e "$W" ] && { log "$W exists"; exit 1; }
bash pkg/tools/driver_guard.sh check evidence/driver-baseline.txt >> "$G" 2>&1; rc=$?; log "guard before rc=$rc"; [ $rc -eq 3 ] && exit 3
sudo -n /usr/bin/systemctl stop openclaw-qwen38-next.service; log "prod stopped ($(systemctl is-active openclaw-qwen38-next.service))"
MON=
finish() {
  [ -n "$MON" ] && kill "$MON" 2>/dev/null
  [ -f "$O/server.pid" ] && bash scratch/hp/hp_stop.sh "$O" >> "$G" 2>&1
  bash pkg/tools/driver_guard.sh check evidence/driver-baseline.txt >> "$G" 2>&1; local rc=$?; log "guard after rc=$rc"
  if [ $rc -eq 3 ]; then log "guard failed: production left stopped"; return; fi
  sudo -n /usr/bin/systemctl start openclaw-qwen38-next.service
  for i in $(seq 1 60); do sleep 5; curl -sf -m 3 http://127.0.0.1:18343/ready > /dev/null 2>&1 && break; done
  log "prod started ($(systemctl is-active openclaw-qwen38-next.service), ready: $(curl -s -m 3 -o /dev/null -w '%{http_code}' http://127.0.0.1:18343/ready))"
  log HTTP_DONE
}
trap finish EXIT
sleep 5
python3 -IB scratch/pa_fixtures.py "$W" 18344 > "$O/fixtures.txt" 2>&1 || { log "fixtures failed"; exit 1; }
grep -n "raise IncompleteRead" "$D/http/client.py" | cut -d: -f1 | tr '\n' ' ' > "$O/b5.expected"
# v3.0.463: b5.code holds the lines that raise it in code; two of grep's lines are comments ("# Ideally, we would raise ...").
grep -n "raise IncompleteRead" "$D/http/client.py" | grep -v -E "^[0-9]+:[[:space:]]*#" | cut -d: -f1 | tr '\n' ' ' > "$O/b5.code"
bash scratch/hp/hp_serve.sh "$B" "$O" 3400 $EXTRA >> "$G" 2>&1 || { log "serve failed"; exit 1; }
SP=$(cat "$O/server.pid"); log "serving ($B, PARK 3400 $EXTRA)"
grep -E "host tier|page cache|tables read" "$O/serve.txt" | sed "s#$HOME/#~/#" >> "$G"
( while [ -d /proc/$SP ]; do echo "$(date +%s) $(awk '/VmRSS/{print $2}' /proc/$SP/status 2>/dev/null) $(awk '/^MemFree/{print $2}' /proc/meminfo) $(awk '/^MemAvailable/{print $2}' /proc/meminfo)"; sleep 2; done ) > "$O/host_mem.txt" 2>/dev/null &
MON=$!
nreq() { grep -c '"request_end"' "$LOGF" 2>/dev/null || true; }
rec() { echo "$1 rc=$2 wall=$(python3 -IB -c 'import sys,time; print("%.1f" % (time.time()-float(sys.argv[1])))' "$3") requests=$4..$(nreq)" >> "$S"; log "step $1 rc=$2"; }
pi_() {  # <name> <continue 0/1> <prompt>
  local a t0 rc; a=$(nreq); t0=$(date +%s.%N)
  if [ "$2" = 1 ]; then (cd "$D" && timeout 3600 "$PI" -p -c -nc -na --thinking high --session-dir "$D/.sessions" "$3" > "$O/out_$1.txt" 2>&1 < /dev/null); rc=$?
  else (cd "$D" && timeout 3600 "$PI" -p -nc -na --thinking high --session-dir "$D/.sessions" "$3" > "$O/out_$1.txt" 2>&1 < /dev/null); rc=$?; fi
  rec "$1" $rc "$t0" "$a"
}
CH=$O/codex_home; mkdir -p "$CH"
cat > "$CH/config.toml" <<EOF
model = "openclaw/Qwen4-35B-A3B"
model_provider = "q4lab"
model_reasoning_effort = "high"
web_search = "disabled"

[model_providers.q4lab]
name = "Qwen4 lab"
base_url = "http://127.0.0.1:18344/v1"
wire_api = "responses"
env_key = "Q4LAB_KEY"
model_catalog_url = "http://127.0.0.1:18344/v1/codex/models"
request_max_retries = 0
stream_max_retries = 0
EOF
export CODEX_HOME=$CH Q4LAB_KEY=dummy
cx() {  # <name> <work dir> <stdin file or -> <codex exec args...>
  local n=$1 w=$2 in=$3 a t0 rc; shift 3; a=$(nreq); t0=$(date +%s.%N)
  if [ "$in" = - ]; then (cd "$w" && timeout 1800 "$CODEX" exec "$@" > "$O/$n.jsonl" 2> "$O/$n.err" < /dev/null); rc=$?
  else (cd "$w" && timeout 1800 "$CODEX" exec "$@" > "$O/$n.jsonl" 2> "$O/$n.err" < "$in"); rc=$?; fi
  rec "$n" $rc "$t0" "$a"
}
tid() { python3 -IB - "$1" <<'PY'
import json, re, sys
for l in open(sys.argv[1]):
    m = re.search(r'"(?:thread_id|session_id)"\s*:\s*"([0-9a-f-]{36})"', l)
    if m:
        print(m.group(1)); break
PY
}
newest() { ls -t $(find "$CH/sessions" -name 'rollout-*.jsonl' 2>/dev/null) 2>/dev/null | head -1 | grep -o -E '[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}' | tail -1; }
X1=$O/x1; X2=$O/x2; mkdir -p "$X1" "$X2"
head -c 12 /dev/urandom | od -An -tx1 | tr -d ' \n' > "$X1/nonce.txt"; cp "$X1/nonce.txt" "$O/nonce.expected"
python3 -IB - "$O" 100000 <<'PY' >> "$G" 2>&1
import json, random, sys, urllib.request
o, target = sys.argv[1], int(sys.argv[2])
r = random.Random(20261217)
words = ("time year people way day man thing woman life child world school state family student group country problem hand part place case week company system program question work government number night point home water room mother area money story fact month lot right study book eye job word business issue side kind head house service friend father power hour game line end member law car city community name president team minute idea kid body information back parent face others level office door health person art war history party result change morning reason research girl guy moment air teacher force education river garden bridge market winter summer valley signal engine harbor lantern copper meadow canyon orbit ledger").split()
def toks(text):
    q = json.dumps({"model": "openclaw/Qwen4-35B-A3B", "input": text, "max_output_tokens": 1, "reasoning": {"effort": "low"}}).encode()
    rq = urllib.request.Request("http://127.0.0.1:18344/v1/responses", q, {"Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(rq, timeout=120))["usage"]["input_tokens"]
sample = " ".join(r.choice(words) for _ in range(4000))
per_byte = (toks("x" + sample) - toks("x")) / len(sample)
code = "%04X-%s" % (r.randrange(65536), "".join(r.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(4)))
open(o + "/code.expected", "w").write(code)
parts, size, para, need = [], 0, 0, int(target / per_byte)
while size < need:
    para += 1
    p = "[%d] " % para + " ".join(r.choice(words) for _ in range(r.randint(60, 120)))
    parts.append(p); size += len(p) + 2
parts.insert(len(parts) // 3, "[note] The vault code is %s. Keep it safe." % code)
q = ("Below is a long document. Exactly one line in it gives the vault code. Do not run any command: read the document "
     "and reply with only the vault code.\n\n<document>\n" + "\n\n".join(parts) + "\n</document>")
open(o + "/x2_prompt.txt", "w").write(q)
print("x2 document: %d bytes, %.4f tokens per byte, %d paragraphs" % (len(q), per_byte, para))
PY
pi_ p1 0 'Read every .py file under ./email (including ./email/mime) completely: call the read tool on each file, repeatedly with increasing offsets until you reach its end, and do not skip any part. Then give a 10-line overview of how a raw message is parsed into an EmailMessage object.'
cx x1_1 "$X1" - --json --skip-git-repo-check --sandbox workspace-write -C "$X1" -o "$O/x1_1.txt" "Use a shell command to read the file nonce.txt in the current directory, then reply with its exact contents and nothing else."
T1=$(tid "$O/x1_1.jsonl"); [ -n "$T1" ] || T1=$(newest); log "x1 thread $T1"
cx x2_1 "$X2" "$O/x2_prompt.txt" --json --skip-git-repo-check -C "$X2" -o "$O/x2_1.txt" -
T2=$(tid "$O/x2_1.jsonl"); [ -n "$T2" ] || T2=$(newest); log "x2 thread $T2"
pi_ p2 1 'Now read every .py file under ./http completely in the same way. Then explain in 5 lines how http.client reads a chunked response body.'
cx x1_2 "$X1" - resume --json --skip-git-repo-check -o "$O/x1_2.txt" "$T1" "Now reply with that nonce written backwards (reverse the characters), and nothing else. Do not run any command."
cx x2_2 "$X2" - resume --json --skip-git-repo-check -o "$O/x2_2.txt" "$T2" "What is the vault code from the document? Reply with only the code."
pi_ p3 1 'Use the subagent tool with the scout agent to find every place in http/client.py that raises IncompleteRead, and answer with the line numbers and the method each one is in.'
cx x1_3 "$X1" - resume --json --skip-git-repo-check -o "$O/x1_3.txt" "$T1" "Reply with only the first 6 characters of that nonce (not reversed). Do not run any command."
X3=$O/x3; X4=$O/x4; mkdir -p "$X3" "$X4"
head -c 12 /dev/urandom | od -An -tx1 | tr -d ' \n' > "$X3/nonce3.txt"; cp "$X3/nonce3.txt" "$O/nonce3.expected"
cx x3 "$X3" - --json --skip-git-repo-check --sandbox workspace-write -C "$X3" -o "$O/x3.txt" "Use the spawn_agent tool to start exactly one subagent with this task: run a shell command that prints the file nonce3.txt in the current directory, and report the file's exact contents. Wait for the subagent to finish, then reply with only those contents and nothing else." &
XP=$!
sleep 2
pi_ p4 1 'In email/quoprimime.py, add type hints to every public function signature without changing behavior. Then run python3 check_b.py and make sure it prints ok.'
wait $XP
(cd "$X4" && git init -q && printf 'def mean(xs):\n    return sum(xs) / len(xs)\n' > stats.py && git add stats.py && git -c user.name=lab -c user.email=lab@localhost commit -q -m init \
  && printf 'def mean(xs):\n    total = 0\n    for i in range(1, len(xs)):\n        total += xs[i]\n    return total / len(xs)\n' > stats.py) >> "$G" 2>&1
cx x4 "$X4" - review --json -o "$O/x4.txt" --uncommitted
(cd "$D" && timeout 120 python3 -B check_b.py > "$O/chk_b.txt" 2>&1); echo "check_b rc=$? $(tail -n 1 "$O/chk_b.txt" | cut -c1-80)" >> "$S"
grep -c -i -E "panic|error" "$O/serve.txt" | sed 's/^/serve.txt panic|error lines: /' >> "$S"
log "steps done"

#!/usr/bin/env bash
# v3.0.455: smoke of the deployed files: ~/qwen4-prod/run.sh and bin/astral as deployed by q4_deploy_p0.sh, on lab port 18344 with
# its own request log (production stays stopped): the startup line of the lookup switch, one chat request with a repeated passage, and
# the request log's lookup fields. Guard before and after; the server is stopped by its PID.
# usage (from $LAB): bash scratch/q4_p0_smoke.sh > runs/q4/p0_smoke/smoke.txt 2>&1
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
cd "$LAB" || exit 1
O="$LAB/runs/q4/p0_smoke"; mkdir -p "$O"; PORT=18344
G="$HOME/inkling-lab-v3/pkg/tools/driver_guard.sh"; GB="$HOME/inkling-lab-v3/evidence/driver-baseline.txt"
bash "$G" check "$GB" > "$O/guard_pre.txt" 2>&1; rc=$?; echo "guard pre rc=$rc"; [ $rc = 0 ] || exit 3
systemctl is-active --quiet openclaw-qwen38-next.service && { echo "prod is active: not running"; exit 1; }
[ "$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)" -lt 1000 ] || { echo "GPU in use"; exit 1; }
export PALOG="$O/requests.jsonl"
sed -e 's#^export ASTRAL_REQUEST_LOG="$P/logs/requests.jsonl"$#export ASTRAL_REQUEST_LOG="$PALOG"#' \
    -e 's# --port 18343 # --port 18344 #' "$HOME/qwen4-prod/run.sh" > "$O/serve.sh"
[ "$(grep -c '^export ASTRAL_REQUEST_LOG="$PALOG"$' "$O/serve.sh")" = 1 ] && [ "$(grep -c -- '--port 18344 ' "$O/serve.sh")" = 1 ] || { echo "serve.sh edits missing"; exit 1; }
diff "$HOME/qwen4-prod/run.sh" "$O/serve.sh" > "$O/serve_diff.txt"
sh "$O/serve.sh" > "$O/serve.txt" 2>&1 &
SPID=$!
trap 'kill $SPID 2>/dev/null; wait $SPID 2>/dev/null' EXIT
ok=0
for i in $(seq 1 120); do
  kill -0 $SPID 2>/dev/null || { echo "server exited"; break; }
  [ "$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:$PORT/v1/models)" = 200 ] && { ok=1; break; }
  sleep 5
done
echo "ready=$ok"
grep -E "^astral: (loaded|DFlash2|prompt lookup)" "$O/serve.txt" | sed -E 's/ in [0-9.]+ s / /'
if [ $ok = 1 ]; then
  python3 -IB - $PORT > "$O/reply.txt" <<'PY'
import json, sys, urllib.request
p = "def add(a, b):\n    return a + b\n\ndef mul(a, b):\n    return a * b\n"
msg = "Here is a Python file:\n\n" + p * 3 + "\nRepeat the file exactly, once, inside a code block. No explanation."
body = {"model": "openclaw/Qwen4-35B-A3B", "messages": [{"role": "user", "content": msg}], "max_tokens": 600, "temperature": 1.0, "top_p": 0.95, "top_k": 20, "reasoning_effort": "off"}
r = urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:%s/v1/chat/completions" % sys.argv[1], json.dumps(body).encode(), {"Content-Type": "application/json"}), timeout=300)
d = json.loads(r.read())
c = d["choices"][0]
print("finish", c["finish_reason"], "content_chars", len(c["message"].get("content") or ""), "has_def_mul", "def mul" in (c["message"].get("content") or ""), "usage", json.dumps(d["usage"]))
PY
  echo "reply rc=$? $(cat "$O/reply.txt")"
  python3 -IB -c "import json,sys;[print('request_end mode', d['mode'], 'rounds', d['rounds'], 'accepted', d['accepted'], 'lookup_rounds', d.get('lookup_rounds'), 'lookup_accepted', d.get('lookup_accepted')) for d in (json.loads(l)['data'] for l in open(sys.argv[1])) if 'lookup_rounds' in d or d.get('phase') == 'worker']" "$PALOG"
fi
kill $SPID; wait $SPID 2>/dev/null; trap - EXIT
echo "server stopped, $(nvidia-smi --query-gpu=memory.used --format=csv,noheader | head -1)"
bash "$G" check "$GB" > "$O/guard_post.txt" 2>&1; echo "guard post rc=$?"
echo "P0_SMOKE_DONE"

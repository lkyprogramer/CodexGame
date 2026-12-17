#!/usr/bin/env bash
# v3.0.456: production checks through nginx 127.0.0.1:28343 after the restore. The key is read into a
# shell variable (from the nginx map: the key the gate accepts) and given to curl as a header file (process substitution) and to codex as an env var; it is never printed or
# written. Checks: 401 without the key, catalog, chat completions stream (pi), responses stream, codex exec with a tool call.
set -u
L=$HOME/inkling-lab-v3; O=$L/runs/q4/rs/prodchk; rm -rf "$O"; mkdir -p "$O/home" "$O/work"; chmod 700 "$O"
K=$(python3 -IB -c 'import re; print(re.findall(r"\"Bearer ([^\"]*)\"\s+1\s*;", open("/etc/nginx/conf.d/openclaw-28343.conf").read())[0])')
[ -n "$K" ] || { echo "no key"; exit 1; }
B=http://127.0.0.1:28343/v1
AH() { printf 'Authorization: Bearer %s' "$K"; }
LOG=$HOME/qwen4-prod/logs/requests.jsonl; n0=$(wc -l < "$LOG")
echo "1 no key: responses $(curl -s -o /dev/null -w '%{http_code}' -X POST -H 'Content-Type: application/json' --data-binary '{}' $B/responses), catalog $(curl -s -o /dev/null -w '%{http_code}' $B/codex/models)"
curl -s -H @<(AH) "$B/codex/models?client_version=0.178.0" > "$O/catalog.json"
python3 -IB -c 'import json,sys; m=json.load(open(sys.argv[1]))["models"]; print("2 catalog:", [(x["slug"], x["display_name"], [l["effort"] for l in x["supported_reasoning_levels"]], x.get("context_window")) for x in m])' "$O/catalog.json"
printf '%s' '{"model":"openclaw/Qwen4-35B-A3B","stream":true,"max_tokens":1024,"messages":[{"role":"user","content":"What is 17*23? Reply with the number only."}]}' > "$O/chat_req.json"
curl -s -N -H @<(AH) -H 'Content-Type: application/json' --data-binary @"$O/chat_req.json" $B/chat/completions > "$O/chat_sse.txt"
python3 -IB - "$O/chat_sse.txt" <<'PY'
import json, sys
n, done, text, fin = 0, False, "", None
for l in open(sys.argv[1]):
    l = l.strip()
    if not l.startswith("data:"): continue
    d = l[5:].strip()
    if d == "[DONE]": done = True; continue
    n += 1; j = json.loads(d)
    for c in j.get("choices", []):
        text += (c.get("delta") or {}).get("content") or ""
        fin = c.get("finish_reason") or fin
print("3 chat stream: chunks %d, [DONE] %s, finish %s, answer %r" % (n, done, fin, text.strip()[-40:]))
PY
printf '%s' '{"model":"openclaw/Qwen4-35B-A3B","stream":true,"max_output_tokens":1024,"reasoning":{"effort":"low"},"input":[{"type":"message","role":"user","content":[{"type":"input_text","text":"What is 17*23? Reply with the number only."}]}]}' > "$O/resp_req.json"
curl -s -N -H @<(AH) -H 'Content-Type: application/json' --data-binary @"$O/resp_req.json" $B/responses > "$O/resp_sse.txt"
python3 -IB - "$O/resp_sse.txt" <<'PY'
import json, sys
seq, last = [], None
for l in open(sys.argv[1]):
    if l.startswith("event:"):
        e = l[6:].strip()
        if not seq or seq[-1] != e: seq.append(e)
    elif l.startswith("data:"):
        last = json.loads(l[5:])
r = (last or {}).get("response") or {}
txt = [c.get("text") for o in r.get("output", []) if o.get("type") == "message" for c in o.get("content", [])]
print("4 responses stream: events", seq, "| status", r.get("status"), "| text", txt, "| usage", r.get("usage", {}).get("input_tokens"), r.get("usage", {}).get("output_tokens"))
PY
cat > "$O/home/config.toml" <<'EOF'
model = "openclaw/Qwen4-35B-A3B"
model_provider = "q4"
model_reasoning_effort = "xhigh"
web_search = "disabled"
approval_policy = "never"

[model_providers.q4]
name = "Qwen4 4090"
base_url = "http://127.0.0.1:28343/v1"
wire_api = "responses"
env_key = "Q4PROD_KEY"
model_catalog_url = "http://127.0.0.1:28343/v1/codex/models"
stream_idle_timeout_ms = 300000
EOF
N=$(head -c 12 /dev/urandom | od -An -tx1 | tr -d ' \n'); echo "$N" > "$O/work/nonce.txt"
cd "$O/work"
t0=$(date +%s)
CODEX_HOME=$O/home Q4PROD_KEY=$K PATH=$L/tools-ext/codex-0.178.0-alpha.5/path:$PATH timeout 600 $L/tools-ext/codex-0.178.0-alpha.5/bin/codex-x86_64-unknown-linux-musl exec --json --skip-git-repo-check --sandbox workspace-write -C "$O/work" -o "$O/last.txt" "Use a shell command to read the file nonce.txt in the current directory, then reply with its exact contents and nothing else." > "$O/run.jsonl" 2> "$O/run.err" < /dev/null
rc=$?
A=$(cat "$O/last.txt" 2>/dev/null | tr -d '\140 \n')
echo "5 codex exec via nginx: rc=$rc $(( $(date +%s) - t0 )) s, answer == nonce: $([ "$A" = "$N" ] && echo true || echo false), commands: $(grep -c '"command_execution"' "$O/run.jsonl")"
grep -i -E "error|401|unauthor" "$O/run.err" | head -3
AL=/var/log/nginx/openclaw_28343_access.log
if [ -r "$AL" ]; then echo "nginx access (last codex lines):"; grep -E "codex/models|/v1/responses" "$AL" | tail -6 | awk '{print $4, $6, $7, $9}'; else echo "nginx access log not readable"; fi
echo "prod log, requests since the checks began:"
tail -n +$((n0+1)) "$LOG" | python3 -IB -c '
import json, sys
for l in sys.stdin:
    x = json.loads(l)
    if x.get("event") != "request_end": continue
    d = x["data"] if isinstance(x["data"], dict) else json.loads(x["data"])
    print("  %s prompt %s reused %s gen %d finish %s prefill_ms %.0f" % (x["request_id"].split("_")[0], d.get("prompt_tokens"), d.get("reused_tokens"), len(d.get("tokens") or []), d.get("finish"), d.get("prefill_ms") or 0))
'

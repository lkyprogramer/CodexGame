#!/usr/bin/env bash
# v3.0.456 R2 A2 (second run: bwrap of the same Codex release on PATH, approval_policy never): codex exec (0.178.0-alpha.5) against the lab server: read a nonce file with a tool, then a follow-up turn of the
# same session (codex exec resume --last) that needs the first turn's result. Writes runs/q4/rs/a2/.
set -u
L=$HOME/inkling-lab-v3; O=$L/runs/q4/rs/a2; rm -rf "$O"; mkdir -p "$O"
CODEX=$L/tools-ext/codex-0.178.0-alpha.5/bin/codex-x86_64-unknown-linux-musl
H=$L/runs/q4/rs/home; mkdir -p "$H"
cat > "$H/config.toml" <<EOF
model = "openclaw/Qwen4-35B-A3B"
model_provider = "q4lab"
model_reasoning_effort = "xhigh"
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
sed -i '1i approval_policy = "never"\nsandbox_mode = "workspace-write"' "$H/config.toml"
W=$O/work; mkdir -p "$W"
N=$(head -c 12 /dev/urandom | od -An -tx1 | tr -d ' \n'); echo "$N" > "$W/nonce.txt"; echo "$N" > "$O/nonce.expected"
n0=$(wc -l < $L/runs/q4/rs/serve/requests.jsonl)
cd "$W"
export CODEX_HOME=$H Q4LAB_KEY=dummy PATH=$L/tools-ext/codex-0.178.0-alpha.5/path:$PATH
t0=$(date +%s)
timeout 900 "$CODEX" exec --json --skip-git-repo-check --sandbox workspace-write -C "$W" -o "$O/last1.txt" "Use a shell command to read the file nonce.txt in the current directory, then reply with its exact contents and nothing else." > "$O/turn1.jsonl" 2> "$O/turn1.err" < /dev/null
echo "turn1 rc=$? $(( $(date +%s) - t0 )) s" >> "$O/a2.txt"
t0=$(date +%s)
timeout 900 "$CODEX" exec resume --last --json --skip-git-repo-check -o "$O/last2.txt" "Now reply with that nonce written backwards (reverse the characters), and nothing else. Do not run any command." > "$O/turn2.jsonl" 2> "$O/turn2.err" < /dev/null
echo "turn2 rc=$? $(( $(date +%s) - t0 )) s" >> "$O/a2.txt"
python3 -IB - "$O" <<'PY' >> "$O/a2.txt"
import json, sys
o = sys.argv[1]
n = open(o + "/nonce.expected").read().strip()
a1 = open(o + "/last1.txt").read().strip() if __import__("os").path.exists(o + "/last1.txt") else ""
a2 = open(o + "/last2.txt").read().strip() if __import__("os").path.exists(o + "/last2.txt") else ""
print("turn1 answer == nonce:", a1.strip("` \n") == n, "| turn2 answer == reversed:", a2.strip("` \n") == n[::-1])
for t in ("turn1", "turn2"):
    kinds = {}
    for l in open("%s/%s.jsonl" % (o, t)):
        try:
            e = json.loads(l)
        except ValueError:
            continue
        k = e.get("type", "?")
        it = e.get("item") or {}
        if it.get("type"):
            k += ":" + it["type"]
            if it["type"] == "command_execution" and e["type"] == "item.completed":
                print(t, "command exit", it.get("exit_code"), "status", it.get("status"))
        kinds[k] = kinds.get(k, 0) + 1
    print(t, json.dumps(kinds, sort_keys=True))
PY
n1=$(wc -l < $L/runs/q4/rs/serve/requests.jsonl)
echo "server log lines $n0 -> $n1" >> "$O/a2.txt"
tail -n +$((n0+1)) $L/runs/q4/rs/serve/requests.jsonl | python3 -IB -c '
import json, sys
for l in sys.stdin:
    x = json.loads(l)
    if x.get("event") != "request_end": continue
    d = x["data"]
    print("request: prompt %d, reused %s, generated %d, finish %s, prefill_ms %s" % (d.get("prompt_tokens"), d.get("reused_tokens"), len(d.get("tokens") or []), d.get("finish"), d.get("prefill_ms")))
' >> "$O/a2.txt"
echo A2_DONE >> "$O/a2.txt"

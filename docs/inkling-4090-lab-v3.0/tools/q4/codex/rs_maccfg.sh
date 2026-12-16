#!/usr/bin/env bash
# v3.0.456: the config given to the user for the Mac (no env_key, default retries) with codex exec on the 4090.
set -u
L=$HOME/inkling-lab-v3; O=$L/runs/q4/rs/maccfg; rm -rf "$O"; mkdir -p "$O/home" "$O/work"
cat > "$O/home/config.toml" <<'EOF'
model = "openclaw/Qwen4-35B-A3B"
model_provider = "q4lab"
model_reasoning_effort = "xhigh"
web_search = "disabled"

[model_providers.q4lab]
name = "Qwen4 4090 (lab)"
base_url = "http://127.0.0.1:18344/v1"
wire_api = "responses"
model_catalog_url = "http://127.0.0.1:18344/v1/codex/models"
stream_idle_timeout_ms = 300000
EOF
cd "$O/work"
CODEX_HOME=$O/home PATH=$L/tools-ext/codex-0.178.0-alpha.5/path:$PATH timeout 300 $L/tools-ext/codex-0.178.0-alpha.5/bin/codex-x86_64-unknown-linux-musl exec --json --skip-git-repo-check -C "$O/work" -o "$O/last.txt" "Reply with the word pong." > "$O/run.jsonl" 2> "$O/run.err" < /dev/null
echo "rc=$? answer=$(cat "$O/last.txt" 2>/dev/null)"
grep -i -E "error|warn" "$O/run.err" | head -3
CODEX_HOME=$O/home timeout 60 $L/tools-ext/codex-0.178.0-alpha.5/bin/codex-x86_64-unknown-linux-musl debug models 2>&1 | head -5 || true

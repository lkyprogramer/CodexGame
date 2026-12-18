#!/usr/bin/env bash
# v3.0.456 R0 (CPU only): Codex 0.178.0-alpha.5 against the capture endpoint (scratch/rs/codex_capture.py) on 127.0.0.1:18399.
set -u
L=$HOME/inkling-lab-v3; R=$L/scratch/rs; O=$L/runs/q4/rs/r0; mkdir -p "$O"
CODEX=$L/tools-ext/codex-0.178.0-alpha.5/bin/codex-x86_64-unknown-linux-musl
python3 -IB "$R/codex_catalog.py" "$R/codex_prompt.md" "$R/catalog.json" > "$O/catalog.txt" || exit 1
H=$O/home; rm -rf "$H"; mkdir -p "$H"
cat > "$H/config.toml" <<EOF
model = "openclaw/Qwen4-35B-A3B"
model_provider = "q4lab"
model_reasoning_effort = "xhigh"
web_search = "disabled"

[model_providers.q4lab]
name = "Qwen4 lab"
base_url = "http://127.0.0.1:18399/v1"
wire_api = "responses"
env_key = "Q4LAB_KEY"
model_catalog_url = "http://127.0.0.1:18399/v1/codex/models"
request_max_retries = 0
stream_max_retries = 0
EOF
W=$O/work; rm -rf "$W"; mkdir -p "$W"
cd "$W" && CODEX_HOME=$H Q4LAB_KEY=dummy timeout 240 python3 -IB "$R/codex_capture.py" "$R/catalog.json" "$O/capture.jsonl" 18399 -- "$CODEX" exec --skip-git-repo-check --sandbox read-only -C "$W" "reply ok" > "$O/run.txt" 2>&1
echo "rc=$?" >> "$O/run.txt"
echo R0_DONE >> "$O/run.txt"

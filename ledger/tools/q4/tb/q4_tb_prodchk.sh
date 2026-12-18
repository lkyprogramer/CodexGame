#!/usr/bin/env bash
# v3.0.465: the last two steps of q4_deploy_tb.sh, run again on their own. Its first run had completed the deploy but called
# rs_prodchk.sh at a stale path (scratch/codex, rc 127; the script now names scratch/rs). Checks through nginx, then the
# sampling and thinking budget the check requests got (production request log, counts only).
# usage (from $LAB): bash scratch/tb/q4_tb_prodchk.sh >> runs/q4/deploy_tb.txt 2>&1
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
LOG="$HOME/qwen4-prod/logs/requests.jsonl"; n0=$(wc -l < "$LOG")
echo "== $(date +%T) checks run again (v3.0.465)"
echo "== rs_prodchk.sh (through nginx 127.0.0.1:28343; the key is never printed)"
bash "$LAB/scratch/rs/rs_prodchk.sh" || echo "rs_prodchk rc=$?"
echo "== sampling and thinking budget of the check requests (production request log since the checks began)"
tail -n +$((n0+1)) "$LOG" | python3 -IB -c '
import json, sys
filled = {}
for l in sys.stdin:
    x = json.loads(l); d = x.get("data") or {}
    if x["event"] == "request_prompt":
        filled[x["request_id"]] = d.get("sampling_filled")
    elif x["event"] == "request_end":
        print("  %s filled %s mode %s finish %s think_budget %s think_tokens %s forced %s" % (x["request_id"].split("_")[0].split("-")[0], filled.get(x["request_id"]), d.get("mode"), d.get("finish"), d.get("think_budget"), d.get("think_tokens"), d.get("think_forced")))
'

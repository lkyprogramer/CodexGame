#!/usr/bin/env bash
# v3.0.493 P0 deployment, step 2: the real-client HTTP gate (q4_sched_http.sh, PI_WRAP=pi-pa, as v3.0.491) on a lab server with the
# fork 0cbfa6a binary and the production switches (unchanged by this deployment). Stage 1 passed except --score, whose p0_prefix pass
# runs the MoE without P1 on launches of 1,024 tokens: production's ASTRAL_Q4_MOE_NOREP=1 sizes that path's rows for 8 tokens
# (fork 86be64d, 2026-12-09), so it stopped with "qwen4 rep out" before the report. Here --score runs again with only
# ASTRAL_Q4_MOE_NOREP=0 changed (same bits by its selftest; the split LM head and ASTRAL_P1_PREFILL=all stay) and must meet stage 1's
# criteria; then the HTTP gate. Waits until the production request log has been idle at least 120 s, stops production once and
# starts it again at the end (q4_sched_http.sh, or this script when --score fails).
# usage (from $LAB): (setsid bash scratch/p0d/p0d_http.sh > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
cd "$LAB" || exit 1
O="$LAB/runs/q4/p0dhttp"; [ -e "$O" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$O"
[ "$(grep -c '^PASS' runs/q4/p0d/verdict.txt)" = 8 ] && [ "$(grep '^FAIL' runs/q4/p0d/verdict.txt | cut -d: -f1)" = "FAIL score" ] || { echo "stage 1 not as expected" > "$O/WRAP.txt"; exit 1; }
B="$LAB/runs/q4/bin/astral-q4-0cbfa6a4"; RL="$HOME/qwen4-prod/logs/requests.jsonl"
[ "$(sha256sum "$B" | cut -d' ' -f1)" = ac2008c6189502f48830f8af7c4239031685dc81fce7368e4aefa2d7af539146 ] || { echo "binary sha mismatch" > "$O/WRAP.txt"; exit 1; }
for _ in $(seq 30); do idle=$(( $(date +%s) - $(stat -c %Y "$RL") )); [ "$idle" -ge 120 ] && break; sleep 30; done
[ "$idle" -ge 120 ] || { echo "request log busy (idle $idle s): not stopping production" > "$O/WRAP.txt"; exit 1; }
echo "$(date +%T) request log idle $idle s" > "$O/WRAP.txt"
PROD=openclaw-qwen38-next.service; R="$LAB/runs/q4/p0d"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
guard > "$R/guard_score2_before.txt" 2>&1 || { echo "guard rc=3 before" >> "$O/WRAP.txt"; exit 3; }
sudo -n /usr/bin/systemctl stop $PROD; echo "$(date +%T) production stopped ($(systemctl is-active $PROD))" >> "$O/WRAP.txt"
for _ in $(seq 60); do used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1); [ "$used" -lt 1024 ] && break; sleep 2; done
timeout 1800 bash scratch/p0d/cli_env.sh env ASTRAL_Q4_MOE_NOREP=0 "$B" qwen4-turns "$M" "$D" "$R/score2" --turns 32768,36864,40960 --chain --score --n 256 --tmax 1024 @"$LAB/runs/q4/q417f_smoke/doc_65536.ids" > "$R/score2.log" 2>&1
echo "$(date +%T) score2 rc=$?" >> "$O/WRAP.txt"
python3 -IB - "$R/score2.json" > "$R/score2_verdict.txt" 2>&1 <<'PY'
import json, sys
t = json.load(open(sys.argv[1]))["turns"]
sc = [r["score"] for r in t if r.get("score")]
ks = ("reuse", "split", "p0_prefix")
worst = max(abs(s[k]["mean_delta"]) for s in sc for k in ks)
agree = min(s[k]["argmax_agree"] for s in sc for k in ks)
for s in sc:
    print("positions %d, cold NLL %.5f; " % (s["positions"], s["cold_mean_nll"]) + "; ".join("%s mean delta %+.2e argmax %.4f" % (k, s[k]["mean_delta"], s[k]["argmax_agree"]) for k in ks))
print("replay bitwise %s" % [r["replay_bitwise"] for r in t])
print("SCORE " + ("PASS" if len(sc) == 2 and all(r["replay_bitwise"] for r in t) and worst <= 0.01 and agree >= 0.97 else "FAIL"))
PY
guard > "$R/guard_score2.txt" 2>&1 || { echo "guard rc=3 after score2: production left stopped" >> "$O/WRAP.txt"; exit 3; }
tail -1 "$R/score2_verdict.txt" >> "$O/WRAP.txt"
if ! tail -1 "$R/score2_verdict.txt" | grep -qx "SCORE PASS"; then
  sudo -n /usr/bin/systemctl start $PROD; echo "$(date +%T) score2 did not pass: no HTTP gate; production $(systemctl is-active $PROD)" >> "$O/WRAP.txt"; exit 1
fi
PI_WRAP=pi-pa bash scratch/sched/q4_sched_http.sh "$B" "$O" ASTRAL_Q4_HOST_PARK=30720 ASTRAL_Q4_DROP_LOAD_CACHE=1 ASTRAL_SCHED=1 \
  ASTRAL_Q4_PREFIX_POOL=12 ASTRAL_Q4_DEFAULT_SAMPLING=1 ASTRAL_Q4_THINKING_BUDGET=16384 ASTRAL_Q4_Q6MMA_PIPE=1 ASTRAL_Q4_SAMPLE_SEL=1
echo "$(date +%T) http gate rc=$?" >> "$O/WRAP.txt"
{ python3 -IB scratch/hp/http_sum.py "$O"; python3 -IB scratch/sched/sched_http_sum.py "$O"; } > "$O/http_sum.txt" 2>&1
python3 -IB scratch/tb/tb_sum.py http "$O" > "$O/think.txt" 2>&1
echo "$(date +%T) P0DHTTP_DONE" >> "$O/WRAP.txt"

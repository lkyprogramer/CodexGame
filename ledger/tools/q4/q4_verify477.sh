#!/usr/bin/env bash
# v3.0.477 (user go 2026-12-18 after v3.0.476): where a verify round's time goes, per kernel category, at the widths real traffic
# uses. Production binary and environment (v3.0.465), ASTRAL_PROF_VERIFY=greedy (the HTTP path's verify: each row's argmax on the
# GPU), qwen4-prof on doc_8192 with the DFlash2 draft attached: decode 256, propose / verify widths 1,2,4,8 / commit, 128 reps,
# 300 ms idle between phases. Runs: U1 (untimed warm-up, discarded), K (under the v3.0.475 CUPTI tracer q4_dig475_ktrace.cpp),
# U2 (the wall times). Production is restored when the driver guard stayed unchanged; the trace is analysed afterwards.
# usage (from $LAB): (setsid bash scratch/dig/q4_verify477.sh > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/verify477"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
P="$HOME/qwen4-prod"; F="$P/bin/astral"; PROD=openclaw-qwen38-next.service
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
S="$LAB/scratch/dig"
cd "$LAB" || exit 1
python3 -IB - "$P/run.sh" "$Q/prod_env.sh" <<'PY'
import sys
s = open(sys.argv[1]).read()
i = s.index('\nexec ')
open(sys.argv[2], "w").write(s[:i + 1] + 'env | grep -E "^(ASTRAL_|CUDA_MODULE_LOADING=)" | grep -v "^ASTRAL_REQUEST_LOG=" | sort\necho "RL=$ASTRAL_REQUEST_LOG" >&2\n')
PY
bash "$Q/prod_env.sh" > "$Q/prod_env.txt" 2> "$Q/rl.txt"; rm -f "$Q/prod_env.sh"
grep -q -i -E "key|secret|token=" "$Q/prod_env.txt" && { log "unexpected variable names in prod_env.txt"; exit 1; }
RL=$(grep -m1 '^RL=' "$Q/rl.txt" | cut -d= -f2-); rm -f "$Q/rl.txt"
[ -n "$RL" ] && [ -f "$RL" ] || { log "production request log not found"; exit 1; }
for v in $(compgen -v ASTRAL_); do unset "$v"; done
mapfile -t ENVP < "$Q/prod_env.txt"
IQ=$(grep -m1 '^ASTRAL_Q4_EXPERTS_GGUF=' "$Q/prod_env.txt" | cut -d= -f2-)
cp "$S/ktrace.so" "$LAB/runs/q4/dig475c/doc_8192.ids" "$Q/" || exit 1
log "binary $(sha256sum "$F" | cut -c1-16); ktrace $(sha256sum "$Q/ktrace.so" | cut -c1-16); env $(wc -l < "$Q/prod_env.txt") variables; prod $(systemctl is-active "$PROD")"
t0=$(date +%s); ionice -c3 nice -n 19 cat "$M"/*.safetensors "$D"/*.safetensors "$(dirname "$IQ")"/*.gguf > /dev/null 2>&1; log "page cache: read in $(( $(date +%s) - t0 )) s"
GUARD_BAD=0; STOPPED=0
restore() {
  if [ "$STOPPED" = 1 ] && [ "$GUARD_BAD" = 0 ]; then
    sudo -n /usr/bin/systemctl start "$PROD"; log "prod start rc=$?"; STOPPED=0
    for _ in $(seq 100); do curl -s -m 3 -o /dev/null -w "%{http_code}" http://127.0.0.1:18343/v1/models 2>/dev/null | grep -q 200 && break; sleep 3; done
    log "production $(systemctl is-active "$PROD"); /v1/models $(curl -s -m 5 -o /dev/null -w "%{http_code}" http://127.0.0.1:18343/v1/models)"
  elif [ "$STOPPED" = 1 ]; then log "guard failed: production left stopped"; fi
}
finish() { restore; log "VERIFY477_DONE"; }
g() { guard > "$Q/guard_$1.txt" 2>&1 || { GUARD_BAD=1; log "guard rc=3 at $1"; exit 3; }; }
trap finish EXIT
g before
for _ in $(seq 30); do
  idle=$(( $(date +%s) - $(stat -c %Y "$RL" 2>/dev/null || echo 0) )); [ "$idle" -ge 120 ] && break; sleep 30
done
[ "$idle" -ge 120 ] || { log "request log busy (idle $idle s): not stopping production"; exit 1; }
log "request log idle ${idle}s"
sudo -n /usr/bin/systemctl stop "$PROD"; log "prod stop rc=$? ($(systemctl is-active "$PROD"))"; STOPPED=1
for i in $(seq 90); do used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1); [ "$used" -lt 1024 ] && break; sleep 2; done
[ "$used" -lt 1024 ] || { log "GPU busy ($used MiB used)"; exit 1; }
run() {  # name, extra env...
  local s=$1; shift
  env "${ENVP[@]}" ASTRAL_PROF_VERIFY=greedy "$@" timeout 900 "$F" qwen4-prof "$M" "$Q/$s" --capacity 206848 --tmax 4096 --decode 256 --verify 1,2,4,8 --reps 128 --gap-ms 300 --draft "$D" @"$Q/doc_8192.ids" > "$Q/$s.log" 2>&1
  log "$s rc=$?: $(grep -E '^qwen4-prof: [0-9]+ phases|rror' "$Q/$s.log" | tail -1 | cut -c1-200)"; g "$s"
}
run U1; run K CUDA_INJECTION64_PATH="$Q/ktrace.so" KTRACE_OUT="$Q/K.txt"; run U2
g after
restore
python3 -IB - "$Q" <<'PY' > "$Q/walls.txt" 2>&1
import json, sys
for s in ("U1", "K", "U2"):
    try: d = json.load(open("%s/%s.json" % (sys.argv[1], s)))
    except (OSError, ValueError): print(s, "missing"); continue
    row = []
    for p in d["phases"]:
        if p["name"] == "decode": row.append("decode %.4f ms/step" % (p["wall_ms"] / p["launches"]))
        elif p["name"] == "propose": row.append("propose %.4f ms" % (p["wall_ms"] / p["launches"]))
        elif p["name"].startswith("verify_"): row.append("%s %.4f ms" % (p["name"], p["steady_wall_ms"] / p["steady_reps"]))
        elif p["name"] == "commit": row.append("commit %.4f ms/rep" % (p["wall_ms"] / p["launches"]))
    print(s, " | ".join(row))
PY
log "walls: $(tr '\n' '|' < "$Q/walls.txt")"
nice -n 10 python3 -I "$S/q4_verify477_phases.py" "$Q/K.txt" prefill,decode,propose,warm,verify_1,verify_2,verify_4,verify_8,commit "$Q/phases.json" > "$Q/phases.txt" 2>&1
log "phases rc=$?"
python3 -IB - "$Q/phases.json" <<'PY' > "$Q/graph_ids.txt"
import json, sys
g = json.load(open(sys.argv[1]))["graphs"]
for gid, v in g.items():
    if v["label"] in ("decode", "verify_1", "verify_2", "verify_4", "verify_8"): print(v["label"], gid)
PY
while read -r lab gid; do
  nice -n 10 python3 -I "$S/q4_dig475_ktrace_agg.py" "$Q/K.txt" "graph:$gid" "$Q/kernels_$lab.json" > "$Q/agg_$lab.txt" 2>&1
  log "agg $lab graph $gid rc=$?"
done < "$Q/graph_ids.txt"

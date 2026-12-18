#!/usr/bin/env bash
# Ran as scratch/v1/q4_v1w3.sh.
# v3.0.478 V1 window 3 (user go 2026-12-18): fork 9f075d4, ASTRAL_Q4_Q6MMA_PIPE (astral_gemv_q6_mma_p for matrices of fewer than
# 256 row blocks, the 8-warp form's bits). Arms: O = production binary (cc8ebbd) with the production environment (run.sh); P = the
# new binary, same environment (pipe off); N = P + ASTRAL_Q4_Q6MMA_PIPE=1.
#   S  selftest (new binary): astral_gemv_q6_mma_p bit for bit, nothing failing.
#   V  qwen4-prof on doc_8192 (ASTRAL_PROF_VERIFY=greedy, DFlash2 draft): decode 64, verify widths 1-8 twice, 16 reps; O P N then N P O.
#   X  qwen4-spec --n 256 on doc_8192 and zh_8192, O and N: N's tokens must equal O's (A class).
# Production is stopped for the window and restored when the driver guard stayed unchanged.
# usage (from $LAB): (setsid bash scratch/v1/q4_v1w3.sh > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/v1w3"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
P="$HOME/qwen4-prod"; FO="$P/bin/astral"; F="$LAB/runs/q4/bin/astral-q4-9f075d42"; PROD=openclaw-qwen38-next.service
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
cd "$LAB" || exit 1
[ -x "$F" ] && [ -x "$FO" ] || { log "missing binary"; exit 1; }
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
grep -q '^ASTRAL_Q4_Q6MMA_PIPE=' "$Q/prod_env.txt" && { log "production already sets ASTRAL_Q4_Q6MMA_PIPE"; exit 1; }
for v in $(compgen -v ASTRAL_); do unset "$v"; done
mapfile -t ENVP < "$Q/prod_env.txt"
IQ=$(grep -m1 '^ASTRAL_Q4_EXPERTS_GGUF=' "$Q/prod_env.txt" | cut -d= -f2-)
cp "$LAB/runs/q4/dig475c/doc_8192.ids" "$LAB/runs/q4/l1_w3/zh_8192.ids" "$Q/" || exit 1
log "F $(sha256sum "$F" | cut -c1-16); FO $(sha256sum "$FO" | cut -c1-16); env $(wc -l < "$Q/prod_env.txt") variables; prod $(systemctl is-active "$PROD")"
t0=$(date +%s); ionice -c3 nice -n 19 cat "$M"/*.safetensors "$D"/*.safetensors "$(dirname "$IQ")"/*.gguf > /dev/null 2>&1; log "page cache: read in $(( $(date +%s) - t0 )) s"
GUARD_BAD=0; STOPPED=0
restore() {
  if [ "$STOPPED" = 1 ] && [ "$GUARD_BAD" = 0 ]; then
    sudo -n /usr/bin/systemctl start "$PROD"; log "prod start rc=$?"; STOPPED=0
    for _ in $(seq 100); do curl -s -m 3 -o /dev/null -w "%{http_code}" http://127.0.0.1:18343/v1/models 2>/dev/null | grep -q 200 && break; sleep 3; done
    log "production $(systemctl is-active "$PROD"); /v1/models $(curl -s -m 5 -o /dev/null -w "%{http_code}" http://127.0.0.1:18343/v1/models)"
  elif [ "$STOPPED" = 1 ]; then log "guard failed: production left stopped"; fi
}
finish() { restore; log "V1W3_DONE"; }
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
timeout 1800 "$F" selftest > "$Q/S_selftest.txt" 2>&1
log "S rc=$?: $(grep -c ^PASS "$Q/S_selftest.txt") PASS, $(grep -c ^FAIL "$Q/S_selftest.txt") FAIL; pipe: $(grep -A1 "astral_gemv_q6_mma_p " "$Q/S_selftest.txt" | tr '\n' ' ' | cut -c1-300)"; g S
grep -q "^FAIL" "$Q/S_selftest.txt" && { log "selftest failures: stopping before the timed runs"; exit 1; }
bin() { if [ "$1" = O ]; then echo "$FO"; else echo "$F"; fi; }
extra() { if [ "$1" = N ]; then echo "ASTRAL_Q4_Q6MMA_PIPE=1"; fi; }
for o in 1 2; do
  if [ $o = 1 ]; then order="O P N"; else order="N P O"; fi
  for k in $order; do
    s="V_doc_8192_$k$o"
    env "${ENVP[@]}" ASTRAL_PROF_VERIFY=greedy $(extra $k) timeout 900 "$(bin $k)" qwen4-prof "$M" "$Q/$s" --capacity 206848 --tmax 4096 --decode 64 --verify 1,2,3,4,5,6,7,8,1,2,3,4,5,6,7,8 --reps 16 --gap-ms 100 --draft "$D" @"$Q/doc_8192.ids" > "$Q/$s.log" 2>&1
    log "$s rc=$?: $(grep -E '^qwen4-prof: [0-9]+ phases|rror' "$Q/$s.log" | tail -1 | cut -c1-200)"; g "$s"
  done
done
for c in doc_8192 zh_8192; do
  for k in O N; do
    s="X_${c}_$k"
    env "${ENVP[@]}" $(extra $k) timeout 1200 "$(bin $k)" qwen4-spec "$M" "$D" "$Q/$s" --n 256 --capacity 206848 --tmax 4096 @"$Q/$c.ids" > "$Q/$s.log" 2>&1
    log "$s rc=$?: $(grep -E '^qwen4-spec|rror' "$Q/$s.log" | tail -1 | cut -c1-200)"; g "$s"
  done
done
g after
restore
python3 -IB - "$Q" > "$Q/summary.txt" 2>&1 <<'PY'
import collections, glob, json, os, sys
q = sys.argv[1]
acc = collections.defaultdict(lambda: collections.defaultdict(list))
for f in sorted(glob.glob(os.path.join(q, "V_*.json"))):
    try: d = json.load(open(f))
    except (OSError, ValueError): continue
    k = os.path.basename(f)[:-5].rsplit("_", 1)[1][:-1]
    for p in d["phases"]:
        if p["name"] == "decode": acc[k]["plain"].append(p["wall_ms"] / p["launches"])
        elif p.get("steady_reps"): acc[k][p["rows"]].append(p["steady_wall_ms"] / p["steady_reps"])
print("arm plain w1 w2 w3 w4 w5 w6 w7 w8 (ms, steady, mean of both orders)")
for k in "OPN":
    v = acc[k]
    print(k, " ".join("%.3f" % (sum(v[w]) / len(v[w])) if v[w] else "-" for w in ["plain"] + list(range(1, 9))))
for c in ("doc_8192", "zh_8192"):
    try: a, b = (json.load(open(os.path.join(q, "X_%s_%s.json" % (c, k)))) for k in "ON")
    except (OSError, ValueError): print("SAME", c, "missing"); continue
    sa, sb = a["spec"]["tokens"], b["spec"]["tokens"]
    first = next((i for i, (x, y) in enumerate(zip(sa, sb)) if x != y), None)
    print("SAME %s: plain %s spec %s (first difference %s); spec rounds O %d N %d, decode ms O %.0f N %.0f" % (c, a["plain"]["tokens"] == b["plain"]["tokens"], sa == sb, first, len(a["spec"]["rounds"]), len(b["spec"]["rounds"]), a["spec"]["decode_ms"], b["spec"]["decode_ms"]))
PY
log "summary: $(tr '\n' '|' < "$Q/summary.txt" | cut -c1-1500)"

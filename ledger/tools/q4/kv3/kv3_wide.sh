#!/usr/bin/env bash
# KV-3 3b: verify times by rows at 12K and 150K tokens of context, with ASTRAL_Q4_WIDE=0 and 1 (qwen4-prof, production run.sh environment
# without the pool). Production is stopped once its request log is idle for 120 s, and started again at the end.
# usage (from $LAB): (setsid bash scratch/kv3/kv3_wide.sh <out name> <binary> [ENV=VALUE ...] > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
NAME=${1:?}; B=${2:?}; shift 2; X="$*"
O="$LAB/scratch/kv3"; I="$LAB/scratch/kv3/ids"; R="$LAB/runs/q4/kv3/$NAME"; mkdir -p "$R"; [ -e "$R/STATUS" ] && { echo "STATUS exists" >&2; exit 1; }
cd "$LAB" || exit 1
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$R/STATUS"; }
P="$HOME/qwen4-prod"; PROD=openclaw-qwen38-next.service; RL="$P/logs/requests.jsonl"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
B=$(realpath -e "$B") && [ -f "$B" ] && [ -x "$B" ] || { log "no binary"; exit 1; }
STOPPED=0; BAD=0
g() { guard > "$R/guard_$1.txt" 2>&1 || { BAD=1; log "guard rc=3 at $1"; exit 3; }; }
restore() {
  [ $STOPPED = 1 ] || return
  guard > "$R/guard_end.txt" 2>&1 || { log "guard failed: production left stopped"; return; }
  sudo -n /usr/bin/systemctl start $PROD; log "production start rc=$?"
  for _ in $(seq 72); do curl -sf -m 3 http://127.0.0.1:18345/ready > /dev/null 2>&1 && break; sleep 5; done
  log "production $(systemctl is-active $PROD) ready=$(curl -s -m 3 -o /dev/null -w '%{http_code}' http://127.0.0.1:18345/ready) free=$(nvidia-smi --query-gpu=memory.free --format=csv,noheader)"
}
trap '[ $BAD = 1 ] && log "guard failed: production left stopped" || restore; log KV3_DONE' EXIT
python3 -IB - "$P/run.sh" "$O" <<'PY' || { log "run.sh not as expected"; exit 1; }
import sys
s = open(sys.argv[1]).read(); a = 'export ASTRAL_REQUEST_LOG="$P/logs/requests.jsonl"'; k = 'export ASTRAL_Q4_KVPOOL=5120\nexport ASTRAL_Q4_SESSIONS=4\n'
assert s.count(a) == 1 and s.count(k) == 1 and s.count('\nexec "$P/bin/astral" serve-qwen4 ') == 1
open(sys.argv[2] + "/cli_env.sh", "w").write(s[:s.index('\nexec "$P/bin/astral"') + 1].replace(a, 'unset ASTRAL_REQUEST_LOG').replace(k, '') + 'export ASTRAL_PROF_VERIFY=greedy\nfor kv in $KENV; do export "$kv"; done\nexec "$@"\n')
PY
KENV="" bash "$O/cli_env.sh" test -x "$B" && [ -s "$I/s12k.ids" ] && [ -s "$I/s150k.ids" ] || { log "binary or ids not found from the production environment"; exit 1; }
g before
idle=0; for _ in $(seq 40); do idle=$(( $(date +%s) - $(stat -c %Y "$RL") )); [ "$idle" -ge 120 ] && break; sleep 15; done
[ "$idle" -ge 120 ] || { log "production busy (request log idle $idle s): stop"; exit 1; }
sudo -n /usr/bin/systemctl stop $PROD; log "production stop rc=$? (request log idle $idle s)"; STOPPED=1
for _ in $(seq 60); do used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1); [ "$used" -lt 1024 ] && break; sleep 2; done
[ "$used" -lt 1024 ] || { log "GPU busy ($used MiB)"; exit 1; }
for w in ${WS:-1 0}; do for s in ${SETS:-s12k s150k}; do
  KENV="ASTRAL_Q4_WIDE=$w $X" timeout 600 bash "$O/cli_env.sh" "$B" qwen4-prof "$M" "$R/w$w.$s" --tmax 4096 --draft "$D" --decode 64 --verify ${ROWS:-1,4,8,9,12,16} --reps 24 @"$I/$s.ids" > "$R/w$w.$s.log" 2>&1; log "wide $w $s rc=$? $(tail -1 "$R/w$w.$s.log" | cut -c1-200)"
done; done
g after

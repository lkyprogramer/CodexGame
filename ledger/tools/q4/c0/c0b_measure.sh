#!/usr/bin/env bash
# C0b: the part of C0 (c0_measure.sh) that failed on a wrong width (--verify 1 below the draft block), and forced routes: six token
# streams' routed experts (96 greedy steps each), then verifies of up to 8 rows timed with the experts that rows of 1 to 6 of
# these sessions used (c0_cases.py). Fork fef33da, production run.sh environment, production stopped. Measurement only.
# usage (from $LAB): (setsid bash scratch/c0/c0b_measure.sh > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
O="$LAB/scratch/c0"; R="$LAB/runs/q4/c0b"; mkdir -p "$R"; [ -e "$R/STATUS" ] && { echo "STATUS exists" >&2; exit 1; }
cd "$LAB" || exit 1
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$R/STATUS"; }
P="$HOME/qwen4-prod"; PROD=openclaw-qwen38-next.service; RL="$P/logs/requests.jsonl"; B="$LAB/runs/q4/bin/astral-q4-fef33da2"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
[ -x "$B" ] || { log "no binary"; exit 1; }
STOPPED=0; BAD=0
g() { guard > "$R/guard_$1.txt" 2>&1 || { BAD=1; log "guard rc=3 at $1"; exit 3; }; }
restore() {
  [ $STOPPED = 1 ] || return
  guard > "$R/guard_end.txt" 2>&1 || { log "guard failed: production left stopped"; return; }
  sudo -n /usr/bin/systemctl start $PROD; log "production start rc=$?"
  for _ in $(seq 72); do curl -sf -m 3 http://127.0.0.1:18343/ready > /dev/null 2>&1 && break; sleep 5; done
  log "production $(systemctl is-active $PROD) ready=$(curl -s -m 3 -o /dev/null -w '%{http_code}' http://127.0.0.1:18343/ready) free=$(nvidia-smi --query-gpu=memory.free --format=csv,noheader)"
}
trap '[ $BAD = 1 ] && log "guard failed: production left stopped" || restore; log C0B_DONE' EXIT
python3 -IB - "$P/run.sh" "$O" <<'PY' || { log "run.sh not as expected"; exit 1; }
import sys
s = open(sys.argv[1]).read(); a = 'export ASTRAL_REQUEST_LOG="$P/logs/requests.jsonl"'
assert s.count(a) == 1 and s.count('\nexec "$P/bin/astral" serve-qwen4 ') == 1
open(sys.argv[2] + "/cli_env.sh", "w").write(s[:s.index('\nexec "$P/bin/astral"') + 1].replace(a, 'unset ASTRAL_REQUEST_LOG') + 'export ASTRAL_PROF_VERIFY=greedy\n[ "${C0_ROUTE:-0}" = 1 ] && export ASTRAL_Q4_ROUTE_LOG=1 ASTRAL_PROF_ROUTE_IDS=1\nexec "$@"\n')
PY
python3 -IB "$O/c0_ids.py" "$LAB/runs/q4/p0d/N_replay_requests.jsonl" "$LAB/runs/q4/q417f_smoke/doc_65536.ids" "$O/ids" > "$R/ids.txt" 2>&1 || { log "ids failed"; exit 1; }
g before
idle=0; for _ in $(seq 40); do idle=$(( $(date +%s) - $(stat -c %Y "$RL") )); [ "$idle" -ge 120 ] && break; sleep 15; done
[ "$idle" -ge 120 ] || { log "production busy (request log idle $idle s): stop"; exit 1; }
sudo -n /usr/bin/systemctl stop $PROD; log "production stop rc=$? (request log idle $idle s)"; STOPPED=1
for _ in $(seq 60); do used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1); [ "$used" -lt 1024 ] && break; sleep 2; done
[ "$used" -lt 1024 ] || { log "GPU busy ($used MiB)"; exit 1; }
W=1,2,3,4,6,8,9,10,12,14,16
prof() {  # name, route 0/1, args...
  local n=$1 r=$2; shift 2
  C0_ROUTE=$r timeout 600 bash "$O/cli_env.sh" "$B" qwen4-prof "$M" "$R/$n" --tmax 4096 --draft "$D" "$@" > "$R/$n.log" 2>&1; log "$n rc=$? $(tail -1 "$R/$n.log" | cut -c1-160)"
}
for s in s12k s60k s150k s5k s3k doc8k; do prof route_$s 1 --decode 96 --verify 8 --reps 1 @"$O/ids/$s.ids"; done
g route
python3 -IB "$O/c0_cases.py" "$R" "$O/ids/cases.json" > "$R/distinct.json" 2>&1; log "cases rc=$?"
prof force 0 --decode 64 --verify 1,2,3,4,5,6,8 --reps 48 --force "$O/ids/cases.json" @"$O/ids/s12k.ids"
g after

#!/usr/bin/env bash
# KV-1 gate (step 1 of the concurrent decode plan; user go 2026-12-22). N = the fork with ASTRAL_Q4_KVPOOL on, O = the same binary with
# it off, P = the production binary; all with the production run.sh environment. Production is stopped and started again at the end
# (it stays stopped if the driver guard fails).
#   1. selftest of N (SELF=<groups>: only those)
#   2. per arm: the interleaved set (kv1_mix.py), then the 102-request Pi set (seed 487000 + i), then p0d_http_check.py
# Criteria, fixed before the run: selftest rc 0; both sets give the same deltas in every arm and the Pi set those of v3.0.490's S1;
# conc.py PASS (N, and T: N with a pool so small that conversations leave for the host); N/P round time <= 1.01 and prefill <= 1.03 on the Pi set; coming back to a parked conversation (park_ms + grow_ms of the interleaved
# set, sum) not slower than P; http check 12 PASS; no panic line.
# usage (from $LAB): (setsid bash scratch/kv1/gate.sh <out name> <binary> <pool MiB> "<arms>" "<sets>" > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
NAME=${1:?}; BN=${2:?}; POOL=${3:?}; ARMS=${4:-N P O}; SETS=${5:-mix pi check}
O="$LAB/scratch/kv1"; R="$LAB/runs/q4/kv1/$NAME"; mkdir -p "$R"; [ -e "$R/STATUS" ] && { echo "STATUS exists" >&2; exit 1; }
cd "$LAB" || exit 1
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$R/STATUS"; }
P="$HOME/qwen4-prod"; PROD=openclaw-qwen38-next.service; RL="$P/logs/requests.jsonl"; BP="$P/bin/astral"
SET="$LAB/runs/q4/v2s0/replay_set.jsonl"; RP="$LAB/scratch/v2/q4_v2_487_replay.py"
[ "$(sha256sum "$BP" | cut -d' ' -f1)" = ac2008c6189502f48830f8af7c4239031685dc81fce7368e4aefa2d7af539146 ] || { log "P is not 0cbfa6a"; exit 1; }
log "N $(sha256sum "$BN" | cut -d' ' -f1) pool $POOL MiB arms $ARMS sets $SETS"
STOPPED=0; BAD=0; TIGHT=${TIGHT:-3300}   # arm T: N with a pool that holds little beside the longest conversation
g() { guard > "$R/guard_$1.txt" 2>&1 || { BAD=1; log "guard rc=3 at $1"; exit 3; }; }
restore() {
  [ $STOPPED = 1 ] || return
  guard > "$R/guard_end.txt" 2>&1 || { log "guard failed: production left stopped"; return; }
  sudo -n /usr/bin/systemctl start $PROD; log "production start rc=$?"
  for _ in $(seq 72); do curl -sf -m 3 http://127.0.0.1:18343/ready > /dev/null 2>&1 && break; sleep 5; done
  log "production $(systemctl is-active $PROD) ready=$(curl -s -m 3 -o /dev/null -w '%{http_code}' http://127.0.0.1:18343/ready) free=$(nvidia-smi --query-gpu=memory.free --format=csv,noheader)"
}
trap '[ $BAD = 1 ] && log "guard failed: production left stopped" || restore; log KV1_DONE' EXIT
python3 -IB - "$P/run.sh" "$O" <<'PY' || { log "run.sh not as expected"; exit 1; }
import re, sys
s = open(sys.argv[1]).read()
a = 'export ASTRAL_REQUEST_LOG="$P/logs/requests.jsonl"'
port = re.findall(r'--port (\d+)', s)
assert s.count(a) == 1 and s.count('\nexec "$P/bin/astral" serve-qwen4 ') == 1 and port in (["18343"], ["18345"])
lab = s.replace(a, 'export ASTRAL_REQUEST_LOG="$P0LOG" ASTRAL_REQUEST_LOG_ROUNDS=1 ASTRAL_Q4_KVPOOL="$KPOOL"')
open(sys.argv[2] + "/lab_run.sh", "w").write(lab.replace('\nexec "$P/bin/astral" serve-qwen4 ', '\nexec "$P0BIN" serve-qwen4 ').replace('--port ' + port[0], '--port 18355'))
PY
[ -e "$O/mix.jsonl" ] || python3 -IB "$O/mix.py" build "$SET" "$O/mix.jsonl" | tee -a "$R/STATUS"
g before
idle=0; for _ in $(seq 40); do idle=$(( $(date +%s) - $(stat -c %Y "$RL") )); [ "$idle" -ge 120 ] && break; sleep 15; done
[ "$idle" -ge 120 ] || { log "production busy (request log idle $idle s): stop"; exit 1; }
sudo -n /usr/bin/systemctl stop $PROD; log "production stop rc=$? (request log idle $idle s)"; STOPPED=1
for _ in $(seq 60); do used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1); [ "$used" -lt 1024 ] && break; sleep 2; done
[ "$used" -lt 1024 ] || { log "GPU busy ($used MiB)"; exit 1; }
env ${SELF:+ASTRAL_SELFTEST_ONLY=$SELF} timeout 1800 nice -n 5 "$BN" selftest > "$R/selftest.txt" 2>&1; rc=$?; log "selftest rc=$rc $(tail -1 "$R/selftest.txt")"
[ $rc = 0 ] || exit 1
stopall() { local p=$1 c; for c in $(cat /proc/$p/task/*/children 2>/dev/null); do stopall "$c"; done; kill -TERM "$p" 2>/dev/null; }
arm() {
  local n=$1 bin=$2 pool=$3 bp ok=0 t x mon
  (P0LOG="$R/$n"_requests.jsonl P0BIN="$bin" KPOOL=$pool setsid bash "$O/lab_run.sh" > "$R/$n"_server.log 2>&1 < /dev/null & echo $! > "$O/$n.pid")
  sleep 2; bp=$(cat "$O/$n.pid")
  for _ in $(seq 120); do curl -sf -m 3 http://127.0.0.1:18355/ready > /dev/null 2>&1 && { ok=1; break; }; kill -0 "$bp" 2>/dev/null || break; sleep 2; done
  if [ $ok = 1 ]; then
    [ "$(grep -c 'KV pool of' "$R/$n"_server.log)" = $([ "$pool" -gt 0 ] && echo 1 || echo 0) ] || { log "$n: pool switch not as asked"; stopall "$bp"; exit 1; }
    log "$n up free=$(nvidia-smi --query-gpu=memory.free --format=csv,noheader)"
    nvidia-smi --query-gpu=memory.free --format=csv,noheader,nounits -lms 500 > "$R/$n"_free.txt 2>/dev/null & mon=$!
    for x in $SETS; do
      t=$(date +%s); : > "$R/$n"_requests.jsonl.mark; local b0; b0=$(stat -c %s "$R/$n"_requests.jsonl 2>/dev/null || echo 0)
      case $x in
        mix) python3 -IB "$RP" run "$O/mix.jsonl" http://127.0.0.1:18355 "$R/$n"_mix.jsonl --seed 495000;;
        pi) python3 -IB "$RP" run "$SET" http://127.0.0.1:18355 "$R/$n"_pi.jsonl --seed 487000;;
        conc) timeout 900 python3 -IB "$O/conc.py" "$O/mix.jsonl" 127.0.0.1 18355 > "$R/$n"_conc.txt 2>&1;;
        check) timeout 900 python3 -IB "$LAB/scratch/p0d/p0d_http_check.py" 127.0.0.1 18355 > "$R/$n"_check.txt 2>&1;;
      esac
      log "$n $x rc=$? $(( $(date +%s) - t )) s"
      tail -c +$((b0 + 1)) "$R/$n"_requests.jsonl > "$R/$n"_"$x"_requests.jsonl
    done
    kill "$mon" 2>/dev/null; log "$n least free $(sort -n "$R/$n"_free.txt | head -1) MiB"
  else log "$n not up: $(tail -2 "$R/$n"_server.log | tr '\n' ' ' | cut -c1-300)"; fi
  stopall "$bp"; for _ in $(seq 60); do kill -0 "$bp" 2>/dev/null || break; sleep 1; done; log "$n stopped; panic lines $(grep -c -i panic "$R/$n"_server.log)"; g "$n"; sleep 5
}
for n in $ARMS; do case $n in N) arm N "$BN" "$POOL";; O) arm O "$BN" 0;; P) arm P "$BP" 0;; T) S0=$SETS; SETS="mix conc"; arm T "$BN" "$TIGHT"; SETS=$S0;; esac; done
restore; STOPPED=0
for n in $ARMS; do
  [ -e "$R/$n"_pi.jsonl ] && log "S1 vs $n $(python3 -IB "$RP" same "$LAB/runs/q4/s4a/S1_replay.jsonl" "$R/$n"_pi.jsonl)"
  [ $n != P ] && [ -e "$R/P_mix.jsonl" ] && log "mix P vs $n $(python3 -IB "$RP" same "$R/P_mix.jsonl" "$R/$n"_mix.jsonl)"
  [ -s "$R/$n"_mix_requests.jsonl ] && python3 -IB "$O/mix.py" table "$R/$n"_mix_requests.jsonl > "$R/$n"_mix_table.txt
  [ -s "$R/$n"_pi_requests.jsonl ] && python3 -IB "$O/mix.py" table "$R/$n"_pi_requests.jsonl > "$R/$n"_pi_table.txt
  [ -e "$R/$n"_check.txt ] && log "$n check $(grep -c PASS "$R/$n"_check.txt) PASS $(grep -c FAIL "$R/$n"_check.txt) FAIL"
done

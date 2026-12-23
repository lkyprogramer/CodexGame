#!/usr/bin/env bash
# KV-3 gate (lazy state and merged rows, ASTRAL_Q4_LAZY). All arms run the production run.sh environment:
#   S = the new binary, L = S with ASTRAL_Q4_LAZY=1, M = L with ASTRAL_Q4_MERGE=8, O / K = S / L with sessions off, P = the production binary.
# A .. D = L with the settings in ENV_A .. ENV_D. EXTRA="NAME=VALUE ..." is exported to the L, M and K arms after run.sh's settings.
# Sets and what they compare: kv2_gate.sh. Production is stopped once its request log is idle for 120 s and started again at the end
# (it stays stopped if the driver guard fails).
# usage (from $LAB): (setsid bash scratch/kv3/gate.sh <out name> <binary> "<arm:set,set ...>" > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
NAME=${1:?}; BN=${2:?}; ARMS=${3:?}; POOL=5120
O="$LAB/scratch/kv3"; T2="$LAB/scratch/kv2"; R="$LAB/runs/q4/kv3/$NAME"; mkdir -p "$R"; [ -e "$R/STATUS" ] && { echo "STATUS exists" >&2; exit 1; }
cd "$LAB" || exit 1
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$R/STATUS"; }
P="$HOME/qwen4-prod"; PROD=openclaw-qwen38-next.service; RL="$P/logs/requests.jsonl"; BP="$P/bin/astral"
SET="$LAB/runs/q4/v2s0/replay_set.jsonl"; RP="$LAB/scratch/v2/q4_v2_487_replay.py"; TU="$T2/turns.py"
BN=$(realpath -e "$BN") && [ -f "$BN" ] && [ -x "$BN" ] || { log "no binary: ${2}"; exit 1; }
[ "$(sha256sum "$BP" | cut -d' ' -f1)" = 7592dd013211976ecaab4adae514e9a14c5c1a5b8ae5e47bc88dd4d93fc9fcaf ] || { log "P is not 2a2e331"; exit 1; }
log "N $(sha256sum "$BN" | cut -d' ' -f1) arms $ARMS"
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
import re, sys
s = open(sys.argv[1]).read()
a, k = 'export ASTRAL_REQUEST_LOG="$P/logs/requests.jsonl"', 'export ASTRAL_Q4_KVPOOL=5120\nexport ASTRAL_Q4_SESSIONS=4\n'
assert s.count(a) == 1 and s.count(k) == 1 and s.count('\nexec "$P/bin/astral" serve-qwen4 ') == 1 and re.findall(r'--port (\d+)', s) == ["18343"]
lab = s.replace(a, 'export ASTRAL_REQUEST_LOG="$P0LOG" ASTRAL_REQUEST_LOG_ROUNDS=1').replace(k, 'export ASTRAL_Q4_KVPOOL="$KPOOL" ASTRAL_Q4_SESSIONS="$KSESS" \nfor kv in $KENV; do export "$kv"; done\n')
open(sys.argv[2] + "/lab_run.sh", "w").write(lab.replace('\nexec "$P/bin/astral" serve-qwen4 ', '\nexec "$P0BIN" serve-qwen4 ').replace('--port 18343', '--port 18355').replace('--draft "$D"', '--draft "${DDIR:-$D}"'))
PY
[ -e "$T2/turns.jsonl" ] || python3 -IB "$TU" build "$SET" "$T2/turns.jsonl" | tee -a "$R/STATUS"
[ -e "$T2/big.jsonl" ] || python3 -IB "$TU" big "$T2/turns.jsonl" "$T2/big.jsonl" | tee -a "$R/STATUS"
g before
idle=0; for _ in $(seq 40); do idle=$(( $(date +%s) - $(stat -c %Y "$RL") )); [ "$idle" -ge 120 ] && break; sleep 15; done
[ "$idle" -ge 120 ] || { log "production busy (request log idle $idle s): stop"; exit 1; }
sudo -n /usr/bin/systemctl stop $PROD; log "production stop rc=$? (request log idle $idle s)"; STOPPED=1
for _ in $(seq 60); do used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1); [ "$used" -lt 1024 ] && break; sleep 2; done
[ "$used" -lt 1024 ] || { log "GPU busy ($used MiB)"; exit 1; }
if [ "${SELF:-}" != skip ]; then
  env ${SELF:+ASTRAL_SELFTEST_ONLY=$SELF} timeout 1800 nice -n 5 "$BN" selftest > "$R/selftest.txt" 2>&1; rc=$?; log "selftest rc=$rc $(tail -1 "$R/selftest.txt")"
  [ $rc = 0 ] || exit 1
fi
stopall() { local p=$1 c; for c in $(cat /proc/$p/task/*/children 2>/dev/null); do stopall "$c"; done; kill -TERM "$p" 2>/dev/null; }
arm() {
  local n=$1 sets=$2 bin=$BN pool=$POOL sess=4 env="" bp ok=0 t x mon b0 rc
  case $n in L) env="ASTRAL_Q4_LAZY=1 ${EXTRA:-}";; M) env="ASTRAL_Q4_LAZY=1 ASTRAL_Q4_MERGE=8 ${EXTRA:-}";; K) sess=1; env="ASTRAL_Q4_LAZY=1 ${EXTRA:-}";; O) sess=1;; P) bin=$BP;; [A-D]) env="ENV_$n"; env="ASTRAL_Q4_LAZY=1 ${!env:-}";; T) env="${ENV_T:-}";; esac
  (P0LOG="$R/$n"_requests.jsonl P0BIN="$bin" KPOOL=$pool KSESS=$sess KENV="$env" setsid bash "$O/lab_run.sh" > "$R/$n"_server.log 2>&1 < /dev/null & echo $! > "$O/$n.pid")
  sleep 2; bp=$(cat "$O/$n.pid")
  for _ in $(seq 120); do curl -sf -m 3 http://127.0.0.1:18355/ready > /dev/null 2>&1 && { ok=1; break; }; kill -0 "$bp" 2>/dev/null || break; sleep 2; done
  if [ $ok = 1 ]; then
    [ "$(grep -c "KV pool of $pool MiB" "$R/$n"_server.log)" = 1 ] && [ "$(grep -c 'requests take turns' "$R/$n"_server.log)" = $([ $sess -gt 1 ] && echo 1 || echo 0) ] || { log "$n: switches not as asked"; stopall "$bp"; exit 1; }
    log "$n up free=$(nvidia-smi --query-gpu=memory.free --format=csv,noheader)"
    nvidia-smi --query-gpu=memory.free --format=csv,noheader,nounits -lms 500 > "$R/$n"_free.txt 2>/dev/null & mon=$!
    for x in ${sets//,/ }; do
      t=$(date +%s); b0=$(stat -c %s "$R/$n"_requests.jsonl 2>/dev/null || echo 0)
      case $x in
        ref) timeout 1500 python3 -IB "$TU" run "$T2/turns.jsonl" 127.0.0.1 18355 "$R/$n"_ref.jsonl 1 > "$R/$n"_ref.txt 2>&1;;
        big) timeout 1500 python3 -IB "$TU" run "$T2/big.jsonl" 127.0.0.1 18355 "$R/$n"_big.jsonl $([ $sess -gt 1 ] && echo 3 || echo 1) > "$R/$n"_big.txt 2>&1;;
        cut) timeout 1500 python3 -IB "$TU" cut "$T2/turns.jsonl" 127.0.0.1 18355 "$R/$n"_cut.jsonl 3 > "$R/$n"_cut.txt 2>&1;;
        follow) timeout 1800 python3 -IB "$TU" follow "$T2/turns.jsonl" "$T2/big.jsonl" 127.0.0.1 18355 "$R/$n"_follow.jsonl $(ls "$R"/[SLMP]_ref.jsonl "$R"/[SLMP]_par?.jsonl "$R"/[SLMP]_cut.jsonl "$R"/[SLMP]_big.jsonl 2>/dev/null) > "$R/$n"_follow.txt 2>&1;;
        gaps) timeout 1500 python3 -IB "$TU" gaps "$T2/turns.jsonl" 127.0.0.1 18355 "$R/$n"_gaps.jsonl $(ls "$R"/[SLMP]_ref.jsonl "$R"/[SLMP]_par?.jsonl "$R"/[SLMP]_cut.jsonl 2>/dev/null) -- $(ls "$R"/O_ref.jsonl "$R"/O_follow.jsonl "$R"/G?_gaps.jsonl 2>/dev/null) > "$R/$n"_gaps.txt 2>&1;;
        par?*) timeout 1500 python3 -IB "$TU" run "$T2/turns.jsonl" 127.0.0.1 18355 "$R/$n"_$x.jsonl "${x:3:1}" > "$R/$n"_$x.txt 2>&1;;
        speed) timeout 900 python3 -IB "$TU" speed 127.0.0.1 18355 > "$R/$n"_speed.txt 2>&1;;
        pi) python3 -IB "$RP" run "$SET" http://127.0.0.1:18355 "$R/$n"_pi.jsonl --seed 487000 > /dev/null 2>&1;;
        pis?) python3 -IB "$RP" run "$SET" http://127.0.0.1:18355 "$R/$n"_$x.jsonl --seed $((487000 + 1000 * ${x:3:1})) > /dev/null 2>&1;;
        dset) v=DSET_$n; python3 -IB "$LAB/scratch/draftft/run.py" "${!v:-${DSET:-}}" 127.0.0.1 18355 "$R/$n"_dset.jsonl "$DSECS" > "$R/$n"_dset.txt 2>&1;;
        eval) timeout 1800 bash "$O/kv3_eval.sh" "$O/items.jsonl" http://127.0.0.1:18355 "$R/$n"_eval > "$R/$n"_eval.txt 2>&1;;
        conc) timeout 900 python3 -IB "$LAB/scratch/kv1/conc.py" "$LAB/scratch/kv1/mix.jsonl" 127.0.0.1 18355 > "$R/$n"_conc.txt 2>&1;;
        check) timeout 900 python3 -IB "$LAB/scratch/p0d/p0d_http_check.py" 127.0.0.1 18355 > "$R/$n"_check.txt 2>&1;;
      esac
      rc=$?; log "$n $x rc=$rc $(( $(date +%s) - t )) s $(tail -1 "$R/$n"_$x.txt 2>/dev/null | cut -c1-200)"
      tail -c +$((b0 + 1)) "$R/$n"_requests.jsonl > "$R/$n"_"$x"_requests.jsonl
      kill -0 "$bp" 2>/dev/null || { log "$n: the server is gone"; break; }
    done
    kill "$mon" 2>/dev/null; log "$n least free $(sort -n "$R/$n"_free.txt | head -1) MiB"
  else log "$n not up: $(tail -2 "$R/$n"_server.log | tr '\n' ' ' | cut -c1-300)"; fi
  stopall "$bp"; for _ in $(seq 60); do kill -0 "$bp" 2>/dev/null || break; sleep 1; done
  log "$n stopped; panic lines $(grep -c -i panic "$R/$n"_server.log); error lines $(grep -c -E 'failed|no room|astral: reset' "$R/$n"_server.log)"; g "$n"; sleep 5
}
for a in $ARMS; do arm "${a%%:*}" "${a#*:}"; done
restore; STOPPED=0
SOLO=$(ls "$R"/O_ref.jsonl "$R"/O_follow.jsonl "$R"/G?_gaps.jsonl 2>/dev/null)
for f in $(ls "$R"/[SLMP]_ref.jsonl "$R"/[SLMP]_par?.jsonl "$R"/[SLMP]_cut.jsonl "$R"/[SLMP]_big.jsonl 2>/dev/null); do [ -n "$SOLO" ] && log "$(basename "$f" .jsonl) $(python3 -IB "$TU" same "$f" $SOLO)"; done
ML=$(ls "$R"/[SLMP]_requests.jsonl 2>/dev/null | grep -E '_(ref|par[0-9]|cut|big|speed)_requests'); [ -n "$ML" ] && python3 -IB "$TU" moves $ML | tee -a "$R/STATUS"
[ -n "$ML" ] && [ -e "$R/O_follow_requests.jsonl" ] && python3 -IB "$TU" pairs "$R"/O_ref_requests.jsonl "$R"/O_follow_requests.jsonl -- $ML | tee -a "$R/STATUS"
for n in S L M A B C D O K P; do
  [ -e "$R/$n"_pi.jsonl ] && log "S1 vs $n $(python3 -IB "$RP" same "$LAB/runs/q4/s4a/S1_replay.jsonl" "$R/$n"_pi.jsonl)"
  [ -e "$R/$n"_check.txt ] && log "$n check $(grep -c PASS "$R/$n"_check.txt) PASS $(grep -c FAIL "$R/$n"_check.txt) FAIL"
done

#!/usr/bin/env bash
# The 23 pull requests merged onto a6c44d5, against a6c44d5 itself (production's binary), production stopped once.
#  selftest of N; Inkling 2 Mini spec-generate (DSpark, DFlash2; two repetitions) P / N: the same tokens; Qwen4 with NVFP4 experts P / N:
#  the same output files; then production's run.sh environment with each binary: solo conversations (ref), a 200,000-token one (big), the 102 pi
#  requests (pi), their token ids (tok), on N also three clients (par3), clients going away (cut), mixed (conc), HTTP checks (check).
# usage (from $LAB): (setsid bash scratch/prs/gate.sh <out name> <binary> [stages] > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
NAME=${1:?}; BN=${2:?}; ST=${3:-self,ink,nv,P,N}
O="$LAB/scratch/prs"; T2="$LAB/scratch/kv2"; R="$LAB/runs/q4/prs/$NAME"; mkdir -p "$R"; [ -e "$R/STATUS" ] && { echo "STATUS exists" >&2; exit 1; }
cd "$LAB" || exit 1
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$R/STATUS"; }
P="$HOME/qwen4-prod"; PROD=openclaw-qwen38-next.service; RL="$P/logs/requests.jsonl"; BP="$P/bin/astral"
SET="$LAB/runs/q4/v2s0/replay_set.jsonl"; RP="$LAB/scratch/v2/q4_v2_487_replay.py"; TU="$T2/turns.py"
[ -x "$BN" ] || { log "no binary $BN"; exit 1; }
[ "$(sha256sum "$BP" | cut -c1-8)" = 688e54da ] || { log "P is not a6c44d5"; exit 1; }
log "N $(sha256sum "$BN" | cut -d' ' -f1) stages $ST"
STOPPED=0; BAD=0
g() { guard > "$R/guard_$1.txt" 2>&1 || { BAD=1; log "guard rc=3 at $1"; exit 3; }; }
restore() {
  [ $STOPPED = 1 ] || return
  guard > "$R/guard_end.txt" 2>&1 || { log "guard failed: production left stopped"; return; }
  sudo -n /usr/bin/systemctl start $PROD; log "production start rc=$?"
  for _ in $(seq 72); do curl -sf -m 3 http://127.0.0.1:18345/ready > /dev/null 2>&1 && break; sleep 5; done
  log "production $(systemctl is-active $PROD) ready=$(curl -s -m 3 -o /dev/null -w '%{http_code}' http://127.0.0.1:18345/ready) free=$(nvidia-smi --query-gpu=memory.free --format=csv,noheader)"
}
trap '[ $BAD = 1 ] && log "guard failed: production left stopped" || restore; log PRS_DONE' EXIT
python3 -IB - "$P/run.sh" "$O" <<'PY' || { log "run.sh not as expected"; exit 1; }
import re, sys
s = open(sys.argv[1]).read()
a = 'export ASTRAL_REQUEST_LOG="$P/logs/requests.jsonl"'
assert s.count(a) == 1 and s.count('\nexec "$P/bin/astral" serve-qwen4 ') == 1 and re.findall(r'--port (\d+)', s) == ["18343"]
s = s.replace(a, 'export ASTRAL_REQUEST_LOG="$P0LOG" ASTRAL_REQUEST_LOG_ROUNDS=1')
open(sys.argv[2] + "/lab_run.sh", "w").write(s.replace('\nexec "$P/bin/astral" serve-qwen4 ', '\nfor kv in $KENV; do export "$kv"; done\nexec "$P0BIN" serve-qwen4 ').replace('--port 18343', '--port 18355'))
PY
g before
idle=0; for _ in $(seq 40); do idle=$(( $(date +%s) - $(stat -c %Y "$RL") )); [ "$idle" -ge 120 ] && break; sleep 15; done
[ "$idle" -ge 120 ] || { log "production busy (request log idle $idle s): stop"; exit 1; }
sudo -n /usr/bin/systemctl stop $PROD; log "production stop rc=$? (request log idle $idle s)"; STOPPED=1
for _ in $(seq 60); do used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1); [ "$used" -lt 1024 ] && break; sleep 2; done
[ "$used" -lt 1024 ] || { log "GPU busy ($used MiB)"; exit 1; }
if [[ ,$ST, == *,self,* ]]; then timeout 1800 nice -n 5 "$BN" selftest > "$R/selftest.txt" 2>&1; log "selftest rc=$? $(tail -1 "$R/selftest.txt")"; g self; fi
bin() { [ "$1" = P ] && echo "$BP" || echo "$BN"; }
if [[ ,$ST, == *,ink,* ]]; then
  A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"
  python3 -IB -c 'import json,sys; v=json.load(open(sys.argv[1])); print(" ".join(map(str, v[:int(sys.argv[2])])))' "$LAB/runs/t17/inputs/ids.json" 20000 > "$R/ink.ids"
  for d in "dspark $MODELS/inkling-native 6" "dflash2 $MODELS/dflash2 7"; do set -- $d
    for b in P N; do ASTRAL_PREFILL_REUSE=1 ASTRAL_CTX=24576 timeout 600 "$(bin $b)" spec-generate "$A1" "$2" "$3" 256 "@$R/ink.ids" > "$R/ink_$1_$b.txt" 2>&1; log "inkling $1 $b rc=$? tokens $(grep -o 'spec tokens: .*' "$R/ink_$1_$b.txt" | sha256sum | cut -c1-12) reused $(grep -c 'K24 prefill graph reused' "$R/ink_$1_$b.txt")"; done
  done; g ink
fi
if [[ ,$ST, == *,nv,* ]]; then
  M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; python3 -IB -c 'import json,sys; print(" ".join(str(x % 90000) for x in json.load(open(sys.argv[1]))[:100]))' "$LAB/runs/t17/inputs/ids.json" > "$R/nv.ids"
  for b in P N; do t=$(date +%s); mkdir -p "$R/nv_$b"; (cd "$R/nv_$b" && ASTRAL_Q4_DENSE=q8 ASTRAL_Q4_KV=fp8 timeout 900 "$(bin $b)" qwen4-gpu "$M" out --capacity 1024 --generate 48 "@$R/nv.ids" > log.txt 2>&1); log "nvfp4 $b rc=$? $(( $(date +%s) - t )) s $(tail -1 "$R/nv_$b/log.txt" | cut -c1-160)"; done
  log "nvfp4 files $(cd "$R/nv_P" && find . -type f ! -name log.txt | wc -l) differing: $(cd "$R/nv_P" && for f in $(find . -type f ! -name log.txt); do cmp -s "$f" "../nv_N/$f" || echo -n "$f "; done)"; g nv
fi
stopall() { local p=$1 c; for c in $(cat /proc/$p/task/*/children 2>/dev/null); do stopall "$c"; done; kill -TERM "$p" 2>/dev/null; }
arm() {
  local n=$1 sets=$2 bp ok=0 t x b0 rc env=""
  case $n in L) env="ASTRAL_Q4_MERGE=0";; O|G*) env="ASTRAL_Q4_MERGE=0 ASTRAL_Q4_SESSIONS=1";; esac
  (P0LOG="$R/$n"_requests.jsonl P0BIN="$(bin ${n:0:1})" KENV="$env" setsid bash "$O/lab_run.sh" > "$R/$n"_server.log 2>&1 < /dev/null & echo $! > "$O/$n.pid")
  sleep 2; bp=$(cat "$O/$n.pid"); t=$(date +%s)
  for _ in $(seq 120); do curl -sf -m 3 http://127.0.0.1:18355/ready > /dev/null 2>&1 && { ok=1; break; }; kill -0 "$bp" 2>/dev/null || break; sleep 1; done
  if [ $ok = 1 ]; then
    log "$n up after $(( $(date +%s) - t )) s free=$(nvidia-smi --query-gpu=memory.free --format=csv,noheader)"
    for x in ${sets//,/ }; do
      t=$(date +%s); b0=$(stat -c %s "$R/$n"_requests.jsonl 2>/dev/null || echo 0)
      case $x in
        ref) timeout 1500 python3 -IB "$TU" run "$T2/turns.jsonl" 127.0.0.1 18355 "$R/$n"_ref.jsonl 1 > "$R/$n"_ref.txt 2>&1;;
        big) timeout 1500 python3 -IB "$TU" run "$T2/big.jsonl" 127.0.0.1 18355 "$R/$n"_big.jsonl 1 > "$R/$n"_big.txt 2>&1;;
        par3) timeout 1500 python3 -IB "$TU" run "$T2/turns.jsonl" 127.0.0.1 18355 "$R/$n"_par3.jsonl 3 > "$R/$n"_par3.txt 2>&1;;
        cut) timeout 1500 python3 -IB "$TU" cut "$T2/turns.jsonl" 127.0.0.1 18355 "$R/$n"_cut.jsonl 3 > "$R/$n"_cut.txt 2>&1;;
        big3) timeout 1500 python3 -IB "$TU" run "$T2/big.jsonl" 127.0.0.1 18355 "$R/$n"_big3.jsonl 3 > "$R/$n"_big3.txt 2>&1;;
        follow) timeout 1800 python3 -IB "$TU" follow "$T2/turns.jsonl" "$T2/big.jsonl" 127.0.0.1 18355 "$R/$n"_follow.jsonl "$R"/L_par3.jsonl "$R"/L_cut.jsonl "$R"/L_big3.jsonl > "$R/$n"_follow.txt 2>&1;;
        gaps) timeout 1500 python3 -IB "$TU" gaps "$T2/turns.jsonl" 127.0.0.1 18355 "$R/$n"_gaps.jsonl "$R"/L_par3.jsonl "$R"/L_cut.jsonl -- $(ls "$R"/O_ref.jsonl "$R"/O_follow.jsonl "$R"/G?_gaps.jsonl 2>/dev/null) > "$R/$n"_gaps.txt 2>&1;;
        eval) timeout 1800 bash "$LAB/scratch/kv3/kv3_eval.sh" "$LAB/scratch/kv3/items.jsonl" http://127.0.0.1:18355 "$R/$n"_eval > "$R/$n"_eval.txt 2>&1;;
        speed) timeout 900 python3 -IB "$TU" speed 127.0.0.1 18355 > "$R/$n"_speed.txt 2>&1;;
        pi) python3 -IB "$RP" run "$SET" http://127.0.0.1:18355 "$R/$n"_pi.jsonl --seed 487000 > "$R/$n"_pi.txt 2>&1;;
        tok) python3 -IB "$O/tok.py" 127.0.0.1 18355 "$R/$n"_tok.jsonl "$SET" "$T2/turns.jsonl" "$T2/big.jsonl" > "$R/$n"_tok.txt 2>&1;;
        conc) timeout 900 python3 -IB "$LAB/scratch/kv1/conc.py" "$LAB/scratch/kv1/mix.jsonl" 127.0.0.1 18355 > "$R/$n"_conc.txt 2>&1;;
        check) timeout 900 python3 -IB "$LAB/scratch/p0d/p0d_http_check.py" 127.0.0.1 18355 > "$R/$n"_check.txt 2>&1;;
      esac
      rc=$?; log "$n $x rc=$rc $(( $(date +%s) - t )) s $(tail -1 "$R/$n"_$x.txt 2>/dev/null | cut -c1-200)"
      tail -c +$((b0 + 1)) "$R/$n"_requests.jsonl > "$R/$n"_"$x"_requests.jsonl
      kill -0 "$bp" 2>/dev/null || { log "$n: the server is gone"; break; }
    done
  else log "$n not up: $(tail -2 "$R/$n"_server.log | tr '\n' ' ' | cut -c1-300)"; fi
  stopall "$bp"; for _ in $(seq 60); do kill -0 "$bp" 2>/dev/null || break; sleep 1; done
  log "$n stopped; panic lines $(grep -c -i panic "$R/$n"_server.log); error lines $(grep -c -E 'failed|no room|astral: reset' "$R/$n"_server.log)"; g "$n"; sleep 3
}
[[ ,$ST, == *,P,* ]] && arm P ref,big,pi,tok,check
[[ ,$ST, == *,N,* ]] && arm N ref,big,pi,tok,par3,cut,conc,check
[[ ,$ST, == *,M,* ]] && arm M eval,speed
[[ ,$ST, == *,L,* ]] && { arm L par3,cut,big3; arm O ref,follow; arm G1 gaps; }
[[ ,$ST, == *,P2,* ]] && arm P2 ref,big,pi
[[ ,$ST, == *,N2,* ]] && arm N2 ref,big,pi
restore; STOPPED=0
for y in N N2 P2; do for x in ref big; do [ -e "$R/P_$x.jsonl" ] && [ -e "$R/${y}_$x.jsonl" ] && log "$y $x vs P: $(python3 -IB "$TU" same "$R/${y}_$x.jsonl" "$R/P_$x.jsonl" | tail -1 | cut -c1-300)"; done
  [ -e "$R/P_pi.jsonl" ] && [ -e "$R/${y}_pi.jsonl" ] && { log "$y pi vs P: $(python3 -IB "$RP" same "$R/P_pi.jsonl" "$R/${y}_pi.jsonl" | cut -c1-300)"; log "$y time $(python3 -IB "$T2/verdict.py" "$R" "$y" P)"; }; done
for x in par3 cut big3; do [ -e "$R/L_$x.jsonl" ] && log "L $x vs alone: $(python3 -IB "$TU" same "$R/L_$x.jsonl" $(ls "$R"/O_ref.jsonl "$R"/O_follow.jsonl "$R"/G?_gaps.jsonl 2>/dev/null) | tail -1 | cut -c1-600)"; done
[ -e "$R/P_tok.jsonl" ] && [ -e "$R/N_tok.jsonl" ] && { cmp -s "$R/P_tok.jsonl" "$R/N_tok.jsonl" && log "token ids: $(wc -l < "$R/P_tok.jsonl") prompts the same" || log "token ids DIFFER"; }
for n in P N; do [ -e "$R/$n"_check.txt ] && log "$n check $(grep -c PASS "$R/$n"_check.txt) PASS $(grep -c FAIL "$R/$n"_check.txt) FAIL"; done

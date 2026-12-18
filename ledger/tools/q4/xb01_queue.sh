#!/usr/bin/env bash
# Queue 2026-12-07f: XB-01 same-standard baseline, rounds 1 + 2 (v3.0.236; contract: docs/07_tasks.md, card "Q4 普通里程碑",
# XB-01). Measurement only: tools/q4/xb01_report.py checks validity and writes the tables. Starts after queue 2026-12-07e
# (Q4-17 M2a) and only if its checker says RESULT PASS (M2a's configuration k = dense Q8_0 + FP8 K/V is the Qwen4 arm).
# Engines, through their HTTP servers and one client (xb01_client.py: streamed /v1/completions, ignore_eos, 256 tokens,
# client-side TTFT and decode timing; rounds run round-major so drift spreads over all cases):
#   Inkling  main binary $LAB/src/astral/target/release/astral (fork main 2231cb1, sha256 d94cf6f9...), A1 + DFlash2 k 7,
#            ASTRAL_* unset (production defaults: T55 chance from 32,768, K24, K25); f16 below MAX_CONTEXT, KV8 above.
#   Qwen4    F astral-q4-3f825885, ASTRAL_P1_PREFILL=all ASTRAL_Q4_DENSE=q8 ASTRAL_Q4_KV=fp8; DFlash2 (block 8).
# Prompts: runs/q4/xb01_inputs (xb01_inputs.py): tok_<L> (same token count) and txt_<L> (same text) at L = 1,024 /
# 8,192 / 16,384 / 32,768 / 65,536 / 131,072 / 163,840 / 204,800.
# Sessions (one GPU job at a time, guard before and after each, nvidia-smi timestamped memory every 100 ms):
#   (Inkling's txt_<L> prompts are its tok_<L> prompts, so Inkling runs tok only and the report uses them for both.)
#   I1  Inkling --draft dflash2 --ctx 98304 (f16): L <= 65,536, plain (speculative false) and spec, 3 rounds
#   Q1  Qwen4 --draft --ctx 133120: L <= 131,072, tok and txt, plain and spec, 3 rounds (v3.0.235 budget: with the
#       draft, 512 MiB spare holds to about 165,809, so spec is measured to 128K)
#   I2  Inkling --draft dflash2 --ctx 205824 (KV8): L >= 131,072, plain and spec, 3 rounds
#   Q2  Qwen4 --no-draft --ctx 206848: L = 163,840 and 204,800, tok and txt, plain, 3 rounds (spec there waits for M2b)
#   P   Qwen4 --draft --ctx 16384, P0 then P1 (v3.0.235 rule): tok_1024, tok_8192, a1, a2, a3, l; spec, 3 rounds each
#   E1  no GPU: xb01_bpb.py, Inkling XM-01 E1 f16 (2231cb1) vs M2a's E_k on the same 283 windows (bits per byte)
#   HI  Inkling --no-draft --ctx 205824, q4_needle.py --effort none, max_tokens 64: M2a's H cases exactly (single
#       neutral x {32,768, 65,536, 131,072, 204,800} x depths 0.1 / 0.25 / 0.5 / 0.75 / 0.9, vt x the same tiers x 0.5 /
#       0.9; T44's keys, vt + 5,000). Qwen4's side is M2a's H_k (same F, arm k, --no-draft --ctx 206848, effort off).
# usage (from $LAB): (setsid bash scratch/xb01_queue.sh <package commit> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/queue_20261207f"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; QENV="ASTRAL_Q4_DENSE=q8 ASTRAL_Q4_KV=fp8"
AST="$LAB/src/astral/target/release/astral"; F="$LAB/runs/q4/bin/astral-q4-3f825885"
A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"; CK="$MODELS/inkling-native"; DF="$MODELS/dflash2"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; DR="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
XI="$LAB/runs/q4/xb01_inputs"; CORPUS="$LAB/runs/t17/inputs/corpus.txt"; Q7A="$LAB/runs/queue_20261207a"
cd "$LAB" || exit 1
log "package $PC; Qwen4 $QENV; waiting for queue 2026-12-07e"
for _ in $(seq 1 600); do grep -q "QUEUE_DONE\|guard rc=3" "$LAB/runs/queue_20261207e/STATUS" 2>/dev/null && break; sleep 30; done
grep -q "QUEUE_DONE" "$LAB/runs/queue_20261207e/STATUS" 2>/dev/null || { log "queue 2026-12-07e did not finish"; exit 1; }
python3 -I scratch/q4_17_m2a_check.py "$LAB/runs/queue_20261207e" > "$Q/m2a_check.txt" 2>&1
tail -1 "$Q/m2a_check.txt" | grep -qx "RESULT PASS" || { log "M2a is not PASS ($(tail -1 "$Q/m2a_check.txt")): XB-01 not run"; exit 1; }
log "M2a RESULT PASS"
sha() { sha256sum "$1" | cut -d' ' -f1; }
[ "$(sha "$F")" = c8155032aa0f8e037f5446035cda8c84f826b917518b60bcf257c3b4050b75af ] || { log "F sha256 mismatch"; exit 1; }
case "$(sha "$AST")" in d94cf6f9*) ;; *) log "Inkling main binary is not d94cf6f9: $(sha "$AST")"; exit 1 ;; esac
[ "$(sha "$XI/manifest.json")" = a4361ba53617e3fdd32d728d6f6cf26bff0578c0dcf0fb300e0eb1beeb7a57f9 ] && python3 -I -c 'import hashlib,json,os,sys
d=sys.argv[1]; m=json.load(open(os.path.join(d,"manifest.json")))
bad=[n for n,v in m["files"].items() if hashlib.sha256(open(os.path.join(d,n),"rb").read()).hexdigest()!=v["sha256"]]
sys.exit(1 if bad or len(m["files"])!=32 else 0)' "$XI" || { log "xb01 inputs do not match their manifest"; exit 1; }
{ sha256sum "$AST" "$F" "$XI/manifest.json" "$CORPUS"; git -C src/astral rev-parse HEAD; } > "$Q/identity.txt"
for p in a1 a2 a3 l; do cp "$Q7A/$p.ids" "$Q/$p.ids" || { log "ids copy failed"; exit 1; }; done
export CUDA_MODULE_LOADING=EAGER
unset ASTRAL_SHARED_ROWS ASTRAL_STATE_COMMIT ASTRAL_GPU_GREEDY ASTRAL_MOE_GROUP ASTRAL_MOE_SORT ASTRAL_P1_PREFILL ASTRAL_HC_TILE ASTRAL_Q4_DENSE ASTRAL_Q4_KV ASTRAL_Q4_TMAX ASTRAL_Q4_DENSE_KEEP ASTRAL_KV8 ASTRAL_CTX ASTRAL_SPEC_LOG ASTRAL_SAMPLE
g() { guard > "$Q/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
cases() {  # out, rounds, "tag:ids:spec ..."
  python3 -I -c 'import json,sys
out, rounds = sys.argv[1], int(sys.argv[2])
c = [dict(zip(("tag", "ids", "speculative"), x.split("|"))) for x in sys.argv[3:]]
for x in c: x.update(speculative=x["speculative"] == "1", max_tokens=256, rounds=rounds)
json.dump(c, open(out, "w"), indent=0)' "$@"
}
tiers() {  # matrix-set, from, to: "tag|ids|spec" for tok and txt, plain then spec
  local L m s out=""
  for L in 1024 8192 16384 32768 65536 131072 163840 204800; do
    [ "$L" -ge "$2" ] && [ "$L" -le "$3" ] || continue
    for m in tok txt; do [ "$1" = ink ] && [ $m = txt ] && continue; for s in 0 1; do
      [ "$s" = 1 ] && [ "$4" = plain ] && continue
      out="$out $m$L.$([ $s = 1 ] && echo spec || echo plain)|$XI/${m}_$L.$1.ids|$s"
    done; done
  done; echo "$out"
}
session() {  # name, port, "env words", binary, server words... ; then CASES_FILE or NEEDLE_CASES must be set by the caller
  local name=$1 port=$2 envw=$3 bin=$4 S SP up; shift 4
  local used; used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
  [ "$used" -lt 1024 ] || { log "$name rc=98: GPU busy ($used MiB used)"; return; }
  nvidia-smi --query-gpu=timestamp,memory.used --format=csv,noheader,nounits -lms 100 > "$Q/$name.smi.csv" 2>/dev/null &
  S=$!
  env $envw ASTRAL_REQUEST_LOG="$Q/$name.reqlog.jsonl" "$bin" "$@" --host 127.0.0.1 --port "$port" > "$Q/$name.serve.log" 2>&1 &
  SP=$!
  up=1; for _ in $(seq 1 200); do curl -sf "localhost:$port/health" > /dev/null && { up=0; break; }; kill -0 $SP 2>/dev/null || break; sleep 2; done
  if [ $up = 0 ]; then
    log "$name up: $(grep -m1 "serving" "$Q/$name.serve.log" | cut -c1-200)"
    if [ -n "${CASES_FILE:-}" ]; then
      timeout 14400 python3 -I scratch/xb01_client.py "http://localhost:$port" "$CASES_FILE" "$Q/$name.jsonl" 2> "$Q/$name.client.err"
      log "$name: $(python3 -I -c 'import json,sys; r=[json.loads(l) for l in open(sys.argv[1])]; print(len(r), "requests,", sum(x.get("status")==200 for x in r), "ok")' "$Q/$name.jsonl" 2>&1)"
    else
      local cs m t d key
      for cs in $NEEDLE_CASES; do
        m=${cs%%:*}; t=${cs#*:}; d=${t#*:}; t=${t%%:*}
        key=$((20000 + (t / 1024) * 89 + ${d#0.} * 137 + $([ "$m" = vt ] && echo 5000 || echo 0)))
        timeout 1800 python3 -I scratch/q4_needle.py "http://localhost:$port" "$CORPUS" "$t" "$d" "$key" --mode "$m" --effort "$NEEDLE_EFFORT" --full "$Q/${name}_${m}_${t}_$d.json" >> "$Q/$name.jsonl" 2>> "$Q/$name.err"
      done
      log "$name: $(python3 -I -c 'import json,sys; r=[json.loads(l) for l in open(sys.argv[1])]; print(len(r), "cases,", sum(x["found"] for x in r), "found,", sum(x["fit_ok"] for x in r), "fit")' "$Q/$name.jsonl" 2>&1)"
    fi
  else log "$name: server did not come up: $(tail -2 "$Q/$name.serve.log" | tr '\n' ' ' | cut -c1-300)"; fi
  kill $SP 2>/dev/null; wait $SP 2>/dev/null; kill $S 2>/dev/null; wait $S 2>/dev/null
  log "$name peak $(cut -d, -f2 "$Q/$name.smi.csv" | sort -n | tail -1) MiB"
  g "$name"
}
QE="ASTRAL_P1_PREFILL=all $QENV"
g before
cases "$Q/I1.cases.json" 3 $(tiers ink 1 65536 both); CASES_FILE="$Q/I1.cases.json" session I1 8801 "" "$AST" serve "$A1" --checkpoint "$CK" --draft "$DF" --k 7 --ctx 98304
cases "$Q/Q1.cases.json" 3 $(tiers q4 1 131072 both); CASES_FILE="$Q/Q1.cases.json" session Q1 8802 "$QE" "$F" serve-qwen4 "$M" --draft "$DR" --ctx 133120
cases "$Q/I2.cases.json" 3 $(tiers ink 131072 204800 both); CASES_FILE="$Q/I2.cases.json" session I2 8803 "" "$AST" serve "$A1" --checkpoint "$CK" --draft "$DF" --k 7 --ctx 205824
cases "$Q/Q2.cases.json" 3 $(tiers q4 163840 204800 plain); CASES_FILE="$Q/Q2.cases.json" session Q2 8804 "$QE" "$F" serve-qwen4 "$M" --no-draft --ctx 206848
pc="tok1024.spec|$XI/tok_1024.q4.ids|1 tok8192.spec|$XI/tok_8192.q4.ids|1 a1.spec|$Q/a1.ids|1 a2.spec|$Q/a2.ids|1 a3.spec|$Q/a3.ids|1 l.spec|$Q/l.ids|1"
cases "$Q/P.cases.json" 3 $pc
CASES_FILE="$Q/P.cases.json" session P0 8805 "$QENV" "$F" serve-qwen4 "$M" --draft "$DR" --ctx 16384
CASES_FILE="$Q/P.cases.json" session P1 8806 "$QE" "$F" serve-qwen4 "$M" --draft "$DR" --ctx 16384
unset CASES_FILE
NEEDLE_CASES=""; for t in 32768 65536 131072 204800; do for d in 0.1 0.25 0.5 0.75 0.9; do NEEDLE_CASES="$NEEDLE_CASES single:$t:$d"; done; for d in 0.5 0.9; do NEEDLE_CASES="$NEEDLE_CASES vt:$t:$d"; done; done
NEEDLE_EFFORT=none session HI 8807 "" "$AST" serve "$A1" --checkpoint "$CK" --no-draft --ctx 205824
nice -n 19 python3 -I scratch/xb01_bpb.py "$LAB/runs/xm/xm01_20261205T022415Z/e1_f16.jsonl" "$LAB/runs/queue_20261207e/E_k.jsonl" > "$Q/e1_bpb.json" 2> "$Q/e1_bpb.err"; log "e1 bpb rc=$?"
python3 -I scratch/xb01_report.py "$Q" "$LAB/runs/queue_20261207e/H_k.jsonl" "$Q/xb01" > "$Q/report.txt" 2>&1; log "report: $(tail -1 "$Q/report.txt")"
g after
log "QUEUE_DONE"

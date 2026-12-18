#!/usr/bin/env bash
# Q4-09 (contract: docs/07_tasks.md, Q4 M1 row, v3.0.183): the Qwen4 P0 session (astral xm-score with
# ASTRAL_Q4_PROFILE=P0) on the XM v1 plan, cross-checked against XM-02's llama.cpp run.
#   0. assets: sha256 of the release's json files and shards; the manifest's own sha256 is the asset identity;
#   1. jobs: xm_run.py jobs (profile qwen4/astral/P0) for E1 and E3; jobs of at most CAP tokens (ids + decode + 1) are
#      kept, the rest listed (CAP = 16384; the 124 KiB windows and the 128 KiB E3 prompt are Q4-10's 32K work);
#   2. memory probe: the longest kept E1 job alone; if it fails, CAP drops to 8192 once; the static plan of
#      qwen4-inspect at CAP (launches of 128) is kept next to the measured peaks (report only);
#   3. E1 on the kept jobs, verified on the plan restricted to them;
#   4. invariance and replay: [longest e1l, first e1s, the same e1l] in launches of 37 tokens;
#   5. E3 on the kept jobs, one round;
#   6. q4_09.py cmp: the frozen gates against the llama.cpp run named by runs/xm/LATEST_XM02_LLAMA.
# guard before and after each phase (exit 3 = stop and notify).  usage: q4_09_run.sh ASTRAL_BINARY COMMIT
set -u
source "$HOME/inkling-lab-v3/env.sh"
TOOLS=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd) || exit 1
XB=${1:?astral binary}; COMMIT=${2:?engine commit}; PROF=qwen4/astral/P0
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"
TOK="$MODELS/qwen4/qwen-qwen4-35b-a3b@849378c/tokenizer-compat/tokenizer.json"
PY="$LAB/venv-convert/bin/python"; PLAN="$TOOLS/xm/v1"; CORPUS="$LAB/runs/xm/corpus_v1"; Q="$TOOLS/q4/q4_09.py"
O="$LAB/runs/q4/q409_$(date -u +%Y%m%dT%H%M%SZ)"; mkdir -p "$O" && echo "$O" > "$LAB/runs/q4/LATEST_Q409" || exit 1
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$O/STATUS"; }
g() { guard > "$O/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
[ -x "$XB" ] || { log "missing binary"; exit 1; }
g before
( cd "$M" && sha256sum ./*.json ./*.safetensors ) > "$O/assets.sha256" || { log "asset hash failed"; exit 1; }
ASHA=$(sha256sum "$O/assets.sha256" | cut -c1-64)
{ sha256sum "$XB" "$TOK" "$TOOLS/q4/q4_09_run.sh" "$Q" "$TOOLS/xm/xm_run.py" "$TOOLS/xm/xm.py" "$TOOLS/xm/xm00_contract.json" "$PLAN/plan.json";
  echo "assets $ASHA"; echo "commit $COMMIT"; date -u +%FT%TZ; } > "$O/identity.txt"
log "assets $ASHA binary $(sha256sum "$XB" | cut -c1-16)"
for s in e1 e3; do
  "$PY" -I "$TOOLS/xm/xm_run.py" jobs "$PLAN" "$CORPUS" "$TOK" "$O/$s.all.jobs.jsonl" --suite $s --profile "$PROF" > "$O/jobs_$s.log" 2>&1 || { log "jobs $s failed"; exit 1; }
done
c=1
for CAP in 16384 8192; do
  for s in e1 e3; do "$PY" -I "$Q" filter "$O/$s.all.jobs.jsonl" $CAP "$O/$s.kept.jobs.jsonl" "$O/$s.excluded.json" > "$O/filter_$s.log" 2>&1 || { log "filter failed"; exit 1; }; done
  "$PY" -I -c 'import json, sys; j = [json.loads(l) for l in open(sys.argv[1]) if l.strip()]; open(sys.argv[2], "w").write(json.dumps(max(j, key=lambda x: len(x["ids"]))) + "\n")' "$O/e1.kept.jobs.jsonl" "$O/probe.jobs.jsonl"
  "$PY" -I "$Q" run "$XB" "$M" "$O/probe.jobs.jsonl" "$O/probe_$CAP.jsonl" "$ASHA" "$COMMIT" "$TOK" > "$O/probe_$CAP.log" 2>&1; c=$?
  log "cap $CAP: e1 $(cat "$O/filter_e1.log"); e3 $(cat "$O/filter_e3.log"); probe rc=$c $(tail -1 "$O/probe_$CAP.log")"
  rm -f "$O/probe_$CAP.jsonl"
  [ $c = 0 ] && break
done
[ $c = 0 ] || { log "BLOCKED: the memory probe failed at 8192"; exit 1; }
"$XB" qwen4-inspect "$M" --capacity $CAP --chunk 128 > "$O/plan_$CAP.json" 2> /dev/null; log "plan $CAP rc=$?"
g probe
"$PY" -I "$Q" run "$XB" "$M" "$O/e1.kept.jobs.jsonl" "$O/e1.jsonl" "$ASHA" "$COMMIT" "$TOK" > "$O/e1.log" 2>&1; log "e1 rc=$? $(tail -1 "$O/e1.log")"
"$PY" -I "$Q" verify "$PLAN" "$O/e1.kept.jobs.jsonl" "$O/e1.jsonl" > "$O/e1.verify" 2>&1; log "e1 verify: $(head -1 "$O/e1.verify")"
g e1
"$PY" -I "$Q" pick "$O/e1.kept.jobs.jsonl" "$O/inv.jobs.jsonl" > "$O/inv.pick" 2>&1
"$PY" -I "$Q" run "$XB" "$M" "$O/inv.jobs.jsonl" "$O/inv.jsonl" "$ASHA" "$COMMIT" "$TOK" 37 > "$O/inv.log" 2>&1; log "inv rc=$? $(cat "$O/inv.pick") $(tail -1 "$O/inv.log")"
g inv
"$PY" -I "$Q" run "$XB" "$M" "$O/e3.kept.jobs.jsonl" "$O/e3.jsonl" "$ASHA" "$COMMIT" "$TOK" > "$O/e3.log" 2>&1; log "e3 rc=$? $(tail -1 "$O/e3.log")"
"$PY" -I "$Q" verify "$PLAN" "$O/e3.kept.jobs.jsonl" "$O/e3.jsonl" > "$O/e3.verify" 2>&1; log "e3 verify: $(head -1 "$O/e3.verify")"
g after
LL=$(cat "$LAB/runs/xm/LATEST_XM02_LLAMA" 2>/dev/null)
"$PY" -I "$Q" cmp "$PLAN" "$O" "${LL:-/nonexistent}" > "$O/cmp.out" 2>&1; log "cmp rc=$? $(tail -1 "$O/cmp.out")"
log DONE

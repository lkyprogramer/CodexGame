#!/usr/bin/env bash
# Q4-10b (contract: docs/07_tasks.md, Q4-10 row, v3.0.193): the Qwen4 P0 session (astral xm-score, ASTRAL_Q4_PROFILE=P0)
# on the XM v1 jobs that Q4-09 left out at 16K, cross-checked against XM-02's llama.cpp run.
#   0. assets: sha256 of the release's json files and shards (the manifest's own sha256 is the asset identity);
#   1. jobs: xm_run.py jobs for E1 and E3; kept are the jobs with 16384 < ids + decode + 1 <= CAP;
#   2. memory probe: the longest kept E1 job alone, CAP = 57344, then 49152, then 40960; none fits -> NO_FIT;
#      the qwen4-inspect plan at CAP (launches of 128) is kept next to the measured peaks (report only);
#   3. E1 on the kept jobs, verified on the plan restricted to them;
#   4. invariance: [longest e1l, shortest e1l, the longest again] in launches of 37;
#   5. E3 on the kept jobs, one round;
#   6. q4_10b.py cmp against runs/xm/LATEST_XM02_LLAMA, with the 4 KiB values from runs/q4/LATEST_Q409 (same binary).
# guard before and after each phase (exit 3 = stop and notify).  usage: q4_10b_run.sh ASTRAL_BINARY COMMIT
set -u
source "$HOME/inkling-lab-v3/env.sh"
TOOLS=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd) || exit 1
XB=${1:?astral binary}; COMMIT=${2:?engine commit}; PROF=qwen4/astral/P0
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"
TOK="$MODELS/qwen4/qwen-qwen4-35b-a3b@849378c/tokenizer-compat/tokenizer.json"
PY="$LAB/venv-convert/bin/python"; PLAN="$TOOLS/xm/v1"; CORPUS="$LAB/runs/xm/corpus_v1"; Q="$TOOLS/q4/q4_09.py"; QB="$TOOLS/q4/q4_10b.py"
Q9=$(cat "$LAB/runs/q4/LATEST_Q409" 2>/dev/null); LL=$(cat "$LAB/runs/xm/LATEST_XM02_LLAMA" 2>/dev/null)
O="$LAB/runs/q4/q410b_$(date -u +%Y%m%dT%H%M%SZ)"; mkdir -p "$O" && echo "$O" > "$LAB/runs/q4/LATEST_Q410B" || exit 1
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$O/STATUS"; }
g() { guard > "$O/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
[ -x "$XB" ] || { log "missing binary"; exit 1; }
g before
( cd "$M" && sha256sum ./*.json ./*.safetensors ) > "$O/assets.sha256" || { log "asset hash failed"; exit 1; }
ASHA=$(sha256sum "$O/assets.sha256" | cut -c1-64)
{ sha256sum "$XB" "$TOK" "$TOOLS/q4/q4_10b_run.sh" "$QB" "$Q" "$TOOLS/xm/xm_run.py" "$TOOLS/xm/xm.py" "$TOOLS/xm/xm00_contract.json" "$PLAN/plan.json";
  echo "assets $ASHA"; echo "commit $COMMIT"; echo "q4-09 run $Q9"; echo "llama run $LL"; date -u +%FT%TZ; } > "$O/identity.txt"
log "assets $ASHA binary $(sha256sum "$XB" | cut -c1-16); 4 KiB values from $Q9"
for s in e1 e3; do
  "$PY" -I "$TOOLS/xm/xm_run.py" jobs "$PLAN" "$CORPUS" "$TOK" "$O/$s.all.jobs.jsonl" --suite $s --profile "$PROF" > "$O/jobs_$s.log" 2>&1 || { log "jobs $s failed"; exit 1; }
done
c=1
for CAP in 57344 49152 40960; do
  for s in e1 e3; do "$PY" -I "$QB" band "$O/$s.all.jobs.jsonl" 16384 $CAP "$O/$s.kept.jobs.jsonl" "$O/$s.excluded.json" > "$O/band_$s.log" 2>&1; done
  "$PY" -I -c 'import json, sys; j = [json.loads(l) for l in open(sys.argv[1]) if l.strip()]; open(sys.argv[2], "w").write(json.dumps(max(j, key=lambda x: len(x["ids"]))) + "\n")' "$O/e1.kept.jobs.jsonl" "$O/probe.jobs.jsonl" || { log "no E1 job in the band at $CAP"; exit 1; }
  timeout 3600 "$PY" -I "$Q" run "$XB" "$M" "$O/probe.jobs.jsonl" "$O/probe_$CAP.jsonl" "$ASHA" "$COMMIT" "$TOK" > "$O/probe_$CAP.log" 2>&1; c=$?
  log "cap $CAP: e1 $(cat "$O/band_e1.log"); e3 $(cat "$O/band_e3.log"); probe rc=$c $(tail -1 "$O/probe_$CAP.log")"
  rm -f "$O/probe_$CAP.jsonl"
  [ $c = 0 ] && break
  g "probe_$CAP"
done
[ $c = 0 ] || { log "NO_FIT: the memory probe failed at 40960"; echo "verdict NO_FIT" > "$O/cmp.out"; log DONE; exit 0; }
"$XB" qwen4-inspect "$M" --capacity $CAP --chunk 128 > "$O/plan_$CAP.json" 2> /dev/null; log "plan $CAP rc=$?"
g probe
timeout 10800 "$PY" -I "$Q" run "$XB" "$M" "$O/e1.kept.jobs.jsonl" "$O/e1.jsonl" "$ASHA" "$COMMIT" "$TOK" > "$O/e1.log" 2>&1; log "e1 rc=$? $(tail -1 "$O/e1.log")"
"$PY" -I "$Q" verify "$PLAN" "$O/e1.kept.jobs.jsonl" "$O/e1.jsonl" > "$O/e1.verify" 2>&1; log "e1 verify: $(head -1 "$O/e1.verify")"
g e1
"$PY" -I "$QB" pick "$O/e1.kept.jobs.jsonl" "$O/inv.jobs.jsonl" > "$O/inv.pick" 2>&1
timeout 10800 "$PY" -I "$Q" run "$XB" "$M" "$O/inv.jobs.jsonl" "$O/inv.jsonl" "$ASHA" "$COMMIT" "$TOK" 37 > "$O/inv.log" 2>&1; log "inv rc=$? $(cat "$O/inv.pick") $(tail -1 "$O/inv.log")"
g inv
if [ -s "$O/e3.kept.jobs.jsonl" ]; then
  timeout 3600 "$PY" -I "$Q" run "$XB" "$M" "$O/e3.kept.jobs.jsonl" "$O/e3.jsonl" "$ASHA" "$COMMIT" "$TOK" > "$O/e3.log" 2>&1; log "e3 rc=$? $(tail -1 "$O/e3.log")"
  "$PY" -I "$Q" verify "$PLAN" "$O/e3.kept.jobs.jsonl" "$O/e3.jsonl" > "$O/e3.verify" 2>&1; log "e3 verify: $(head -1 "$O/e3.verify")"
else
  log "e3: no job in the band at $CAP"
fi
g after
"$PY" -I "$QB" cmp "$PLAN" "$O" "${LL:-/nonexistent}" "${Q9:-/nonexistent}" > "$O/cmp.out" 2>&1; log "cmp rc=$? $(tail -1 "$O/cmp.out")"
log DONE

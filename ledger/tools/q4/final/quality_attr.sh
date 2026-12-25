#!/usr/bin/env bash
# Follow-up of the v3.0.516 quality signal: which part of the deployed configuration costs the look-ups of evalset F2 (near-duplicate names, no thinking).
# Arms, all on the deployed binary: R0 (NVFP4 experts, original attention, fp8 KV, no draft); E = R0 + IQ3_S experts; O = R0 + attention overlay;
#   EO = R0 + both; Ad = the deployed run.sh without the draft; A = the deployed run.sh.
# Items: F2, depths 3, 5, 8, seeds 16-79 (192 new items, none used before), evalset_run.py --mode nothink, one replicate, 4 clients.
# Decided before the run: primary = passes against R0, one-sided exact sign test over discordant items, a cost is shown at p < 0.01 (5 comparisons);
#   the part is the one whose arm shows the cost. Production must be stopped; it stays stopped.
# usage (from $LAB): bash scratch/final/quality_attr.sh <out dir>
set -u
source "$HOME/inkling-lab-v3/env.sh" > /dev/null 2>&1
cd "$LAB" || exit 1
Q=$1; mkdir -p "$Q"; P=$HOME/qwen4-prod; F=$P/bin/astral; M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"; OV="$MODELS/qwen4/swift-attn-overlay@b4be5d4"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
[ "$(systemctl is-active openclaw-qwen38-next.service)" = inactive ] || { log "production is not stopped"; exit 1; }
python3 -IB scratch/evalset/evalset.py build --family F2 --depths 3,5,8 --seeds 16-79 --out "$Q/items.jsonl" > "$Q/build.txt" 2>&1 || { log "build failed"; exit 1; }
sed -e 's#^export ASTRAL_REQUEST_LOG=.*#export ASTRAL_REQUEST_LOG="$QLOG"#' -e 's#--port 18343#--port 18355#' "$P/run.sh" > "$Q/run_A.sh"
sed -e 's#--draft  *"[^"]*"#--no-draft#' -e 's#--draft  *$D#--no-draft#' "$Q/run_A.sh" > "$Q/run_Ad.sh"
grep -q 'port 18355' "$Q/run_A.sh" && grep -q -- '--no-draft' "$Q/run_Ad.sh" || { log "run.sh not as expected"; exit 1; }
for v in $(compgen -v ASTRAL_); do unset "$v"; done
SP=; trap '[ -n "$SP" ] && kill $SP' EXIT
for a in R0 A EO E O Ad; do
  for _ in $(seq 60); do [ "$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)" -lt 1024 ] && break; sleep 2; done
  guard > "$Q/guard_$a.txt" 2>&1 || { log "guard rc=3 before $a: STOP"; exit 3; }
  x=(); case $a in E) x=(ASTRAL_Q4_EXPERTS_GGUF="$IQ") ;; O) x=(ASTRAL_Q4_OVERLAY="$OV") ;; EO) x=(ASTRAL_Q4_EXPERTS_GGUF="$IQ" ASTRAL_Q4_OVERLAY="$OV") ;; esac
  case $a in
    A|Ad) QLOG=$Q/reqlog_$a.jsonl bash "$Q/run_$a.sh" > "$Q/serve_$a.log" 2>&1 & ;;
    *) env ASTRAL_P1_PREFILL=all ASTRAL_Q4_DENSE=q8 ASTRAL_Q4_KV=fp8 ASTRAL_REQUEST_LOG="$Q/reqlog_$a.jsonl" "${x[@]}" "$F" serve-qwen4 "$M" --no-draft --ctx 40960 --tmax 4096 --port 18355 > "$Q/serve_$a.log" 2>&1 & ;;
  esac
  SP=$!; ok=; for _ in $(seq 300); do curl -sf -m 3 http://127.0.0.1:18355/health > /dev/null && ok=1 && break; kill -0 $SP 2> /dev/null || break; sleep 2; done
  if [ -n "$ok" ]; then timeout 5400 bash scratch/n24/eval2.sh "$Q/items.jsonl" http://127.0.0.1:18355 "$Q/ev_$a" nothink 1 > "$Q/ev_$a.txt" 2>&1; log "$a rc=$?: $(tail -1 "$Q/ev_$a.txt" | cut -c1-200)"
  else log "$a did not come up: $(tail -2 "$Q/serve_$a.log" | tr '\n' ' ' | cut -c1-300)"; fi
  kill $SP 2> /dev/null; wait $SP 2> /dev/null; SP=; sleep 5
done
guard > "$Q/guard_after.txt" 2>&1 || log "guard rc=3 after"
python3 -IB - "$Q" > "$Q/verdict.txt" <<'PY'
import collections, json, math, os, sys
q = sys.argv[1]; D = {}
for a in ("R0", "E", "O", "EO", "Ad", "A"):
    f = "%s/ev_%s.jsonl" % (q, a)
    if os.path.exists(f):
        D[a] = {x["id"]: x for x in map(json.loads, open(f))}
R = {i: x["grade"] == "pass" for i, x in D["R0"].items()}
for a, d in D.items():
    p = {i: x["grade"] == "pass" for i, x in d.items()}
    dep = collections.Counter(x["depth"] for i, x in d.items() if p[i])
    ro, ao = sum(R[i] and not p.get(i) for i in R), sum(p.get(i, False) and not R[i] for i in R)
    m = ro + ao
    v = sum(math.comb(m, i) for i in range(ro, m + 1)) / 2 ** m
    print("%-3s pass %3d of %d %s; R0-only %d, arm-only %d, one-sided p %.5f%s; mean tokens %.0f" % (a, sum(p.values()), len(p), dict(sorted(dep.items())), ro, ao, v, "  COST" if v < 0.01 and a != "R0" else "", sum(x["completion_tokens"] or 0 for x in d.values()) / len(d)))
PY
log "verdict rc=$?"; log ATTR_DONE

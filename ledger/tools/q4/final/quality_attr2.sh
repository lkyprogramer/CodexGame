#!/usr/bin/env bash
# Second half of quality_attr.sh, whose arms A and Ad did not start: run.sh changes the directory and the log path was relative. The items and the arm R0 are taken from it.
# Arms, no thinking: A (deployed), Ad (deployed, no draft), An (deployed, attention overlay taken away). With thinking, same items: R0t, At, Ant.
# Decided before the run: a cost against R0 (R0t with thinking) = one-sided exact sign test p < 0.01; An against A and Ant against At two-sided, p < 0.01.
# Production must be stopped; it stays stopped.   usage (from $LAB): bash scratch/final/quality_attr2.sh <out dir of quality_attr.sh>
set -u
source "$HOME/inkling-lab-v3/env.sh" > /dev/null 2>&1
cd "$LAB" || exit 1
Q=$(realpath "$1"); P=$HOME/qwen4-prod; F=$P/bin/astral; M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS2"; }
[ "$(systemctl is-active openclaw-qwen38-next.service)" = inactive ] || { log "production is not stopped"; exit 1; }
sed -e 's#^OV=.*#OV=""#' "$Q/run_A.sh" > "$Q/run_An.sh"
grep -q -- '--no-draft' "$Q/run_Ad.sh" && grep -q '^OV=""' "$Q/run_An.sh" && grep -q 'port 18355' "$Q/run_An.sh" || { log "run.sh not as expected"; exit 1; }
sed 's#--max-tokens 3000#--max-tokens 16000#' scratch/n24/eval2.sh > "$Q/eval2_think.sh"; grep -q 'max-tokens 16000' "$Q/eval2_think.sh" || { log "eval2.sh not as expected"; exit 1; } # 3000 would cut long thinking
for v in $(compgen -v ASTRAL_); do unset "$v"; done
SP=; trap '[ -n "$SP" ] && kill $SP' EXIT
serve() { # <config> <arm>
  for _ in $(seq 60); do [ "$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)" -lt 1024 ] && break; sleep 2; done
  guard > "$Q/guard2_$2.txt" 2>&1 || { log "guard rc=3 before $2: STOP"; exit 3; }
  if [ "$1" = R0 ]; then env ASTRAL_P1_PREFILL=all ASTRAL_Q4_DENSE=q8 ASTRAL_Q4_KV=fp8 ASTRAL_REQUEST_LOG="$Q/reqlog_$2.jsonl" "$F" serve-qwen4 "$M" --no-draft --ctx 40960 --tmax 4096 --port 18355 > "$Q/serve_$2.log" 2>&1 &
  else QLOG=$Q/reqlog_$2.jsonl bash "$Q/run_$1.sh" > "$Q/serve_$2.log" 2>&1 & fi
  SP=$!; for _ in $(seq 300); do curl -sf -m 3 http://127.0.0.1:18355/health > /dev/null && return 0; kill -0 $SP 2> /dev/null || return 1; sleep 2; done; return 1
}
for a in A Ad An At Ant R0t; do
  c=${a%t}; m=nothink ev=scratch/n24/eval2.sh; [ "$c" = "$a" ] || { m=think; ev=$Q/eval2_think.sh; }
  if serve "$c" "$a"; then timeout 7200 bash "$ev" "$Q/items.jsonl" http://127.0.0.1:18355 "$Q/ev_$a" $m 1 > "$Q/ev_$a.txt" 2>&1; log "$a rc=$?: $(tail -n 1 "$Q/ev_$a.txt" | cut -c1-200)"
  else log "$a did not come up: $(tail -n 2 "$Q/serve_$a.log" | tr '\n' ' ' | cut -c1-300)"; fi
  kill $SP 2> /dev/null; wait $SP 2> /dev/null; SP=; sleep 5
done
guard > "$Q/guard2_after.txt" 2>&1 || log "guard rc=3 after"
python3 -IB - "$Q" > "$Q/verdict2.txt" <<'PY'
import json, math, os, sys
q = sys.argv[1]; D = {}
for a in ("R0", "E", "O", "EO", "A", "Ad", "An", "R0t", "At", "Ant"):
    f = "%s/ev_%s.jsonl" % (q, a)
    if os.path.exists(f):
        D[a] = {x["id"]: x for x in map(json.loads, open(f))}
P = {a: {i: x["grade"] == "pass" for i, x in d.items()} for a, d in D.items()}
for a, d in D.items():
    print("%-3s pass %3d of %d; mean tokens %.0f" % (a, sum(P[a].values()), len(d), sum(x["completion_tokens"] or 0 for x in d.values()) / len(d)))
def pair(a, b, one):
    if a not in P or b not in P:
        return print(a, b, "missing")
    x = sum(P[a][i] and not P[b].get(i, False) for i in P[a]); y = sum(P[b].get(i, False) and not P[a][i] for i in P[a]); m = x + y
    k = x if one else max(x, y)
    p = min(1, (1 if one else 2) * sum(math.comb(m, j) for j in range(k, m + 1)) / 2 ** m)
    print("%-3s -> %-3s only %d / only %d, %s-sided p %.5f %s" % (a, b, x, y, "one" if one else "two", p, ("COST" if one else "DIFFERENT") if p < 0.01 else "no signal"))
for b in ("A", "Ad", "An"):
    pair("R0", b, True)
pair("A", "An", False)
for b in ("At", "Ant"):
    pair("R0t", b, True)
pair("At", "Ant", False)
PY
log "verdict rc=$?"; log ATTR2_DONE

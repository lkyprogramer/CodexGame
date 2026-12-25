#!/usr/bin/env bash
# The two arms quality_attr2.sh could not start: the preset insists on the attention overlay, so An and Ant are the deployed run.sh with the preset
# written out as variables (astral settings) and the overlay left out. Rules as in quality_attr2.sh: against A and At, two-sided exact sign test, p < 0.01.
# usage (from $LAB): bash scratch/final/quality_attr3.sh <out dir of quality_attr.sh>
set -u
source "$HOME/inkling-lab-v3/env.sh" > /dev/null 2>&1
cd "$LAB" || exit 1
Q=$(realpath "$1"); P=$HOME/qwen4-prod
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS3"; }
[ "$(systemctl is-active openclaw-qwen38-next.service)" = inactive ] || { log "production is not stopped"; exit 1; }
"$P/bin/astral" settings qwen4-rtx4090@1 | grep '^ASTRAL_' | sed 's/^/export /' > "$Q/preset.env"
sed -e 's# ASTRAL_Q4_OVERLAY="$OV"##' -e "s#^exec #. $Q/preset.env; exec #" -e 's#--preset qwen4-rtx4090@1#--ctx 206848 --tmax 4096#' "$Q/run_A.sh" > "$Q/run_An3.sh"
grep -q 'OVERLAY=' "$Q/run_An3.sh" && { log "run.sh not as expected"; exit 1; }
grep -q 'preset.env; exec' "$Q/run_An3.sh" && grep -q -- '--ctx 206848' "$Q/run_An3.sh" && grep -q 'port 18355' "$Q/run_An3.sh" || { log "run.sh not as expected"; exit 1; }
SP=; trap '[ -n "$SP" ] && kill $SP' EXIT
guard > "$Q/guard3_before.txt" 2>&1 || { log "guard rc=3: STOP"; exit 3; }
QLOG=$Q/reqlog_An3.jsonl bash "$Q/run_An3.sh" > "$Q/serve_An3.log" 2>&1 & SP=$!
ok=; for _ in $(seq 300); do curl -sf -m 3 http://127.0.0.1:18355/health > /dev/null && ok=1 && break; kill -0 $SP 2> /dev/null || break; sleep 2; done
[ -n "$ok" ] || { log "did not come up: $(tail -n 2 "$Q/serve_An3.log" | tr '\n' ' ' | cut -c1-300): STOP"; exit 1; }
for a in An:nothink:scratch/n24/eval2.sh Ant:think:$Q/eval2_think.sh; do
  IFS=: read -r x m ev <<< "$a"; bash "$ev" "$Q/items.jsonl" http://127.0.0.1:18355 "$Q/ev_$x" $m 1 > "$Q/ev_$x.txt" 2>&1; log "$x rc=$?: $(tail -n 1 "$Q/ev_$x.txt")"
done
kill $SP; wait $SP 2> /dev/null; SP=; guard > "$Q/guard3_after.txt" 2>&1 || log "guard rc=3 after"
python3 -IB - "$Q" > "$Q/verdict3.txt" <<'PY'
import json, math, sys
D = {a: {x["id"]: x["grade"] == "pass" for x in map(json.loads, open("%s/ev_%s.jsonl" % (sys.argv[1], a)))} for a in ("R0", "E", "O", "EO", "A", "An", "R0t", "At", "Ant")}
def pair(a, b, one=False):
    x = sum(D[a][i] and not D[b][i] for i in D[a]); y = sum(D[b][i] and not D[a][i] for i in D[a]); m = x + y
    p = min(1, (1 if one else 2) * sum(math.comb(m, k) for k in range(x if one else max(x, y), m + 1)) / 2 ** m)
    print("%-3s %d -> %-3s %d: only %d / only %d, %s-sided p %.5f %s" % (a, sum(D[a].values()), b, sum(D[b].values()), x, y, "one" if one else "two", p, "SIGNAL" if p < 0.01 else "no signal"))
pair("A", "An"); pair("At", "Ant"); pair("R0", "An", True); pair("R0t", "Ant", True)
print("not planned, for the reading:"); pair("E", "EO"); pair("EO", "A"); pair("E", "A")
PY
log "verdict rc=$?"; log ATTR3_DONE

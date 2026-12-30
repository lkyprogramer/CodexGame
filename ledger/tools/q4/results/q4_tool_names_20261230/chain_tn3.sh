#!/usr/bin/env bash
# rules_tn3.txt. Writes TN3_MET as the last line of tn3.status only when every rule holds.
source "$HOME/inkling-lab-v3/env.sh" > /dev/null 2>&1
cd "$LAB" || exit 1; O=runs/q4/conc; T=$O/tn3.status; st() { echo "$(date -u +%FT%TZ) $*" >> $T; }
[ "$(cat runs/q4/.gpu-maintenance/owner)" = r29 ] || { st "not mine"; exit 1; }
A=$LAB/runs/q4/bin/astral-q4-7d786405; B=$LAB/runs/q4/bin/astral-q4-92f063c3; [ "$(sha256sum "$B" | cut -c1-16)" = 4a05ca7d51b3569e ] || { st "another binary"; exit 1; }
[ "$(tail -1 $O/tn.status | cut -d' ' -f2)" = TN_DONE ] && grep -q "selftest rc 0" $O/tn.status && grep -q "; FAIL 0$" $O/tn.status && [ "$(grep -c '102/102 same' $O/tn_pi.txt)" = 4 ] || { st "TN rules 1, 2, 4 not met"; exit 1; }
python3 -IB scratch/conc/tn_http.py selftest > $O/tn3.streamcheck.txt 2>&1 || { st "stream checks fail"; exit 1; }
export RUNSH=$LAB/runs/q4/r29/run.preset3.sh; l=
for p in 1 2 3; do
  TN_PUSH=$p bash scratch/conc/gate_tn.sh tn3_A$p "A|$A||namesrec" > /dev/null 2>&1; grep -q "rc=3" $O/tn3_A$p/STATUS && { st "guard STOP"; exit 3; }
  n=$(sed -n 's/^refused for the name exec: //p' $O/tn3_A$p/A_namesrec.txt); st "level $p: 7d786405 refused ${n:-none} for the name, $(tail -1 $O/tn3_A$p/A_namesrec.txt)"; [ "${n:-0}" -ge 5 ] && { l=$p; break; }
done
[ -n "$l" ] || { st "NOT MET: the case is not reached"; exit 1; }
TN_PUSH=$l bash scratch/conc/gate_tn.sh tn3_P "P|$B||names" > /dev/null 2>&1; grep -q "rc=3" $O/tn3_P/STATUS && { st "guard STOP"; exit 3; }
f=$(grep -c ^FAIL $O/tn3_P/P_names.txt); c=$(python3 -I -c 'import json,sys
print(sum((json.loads(l).get("data") or {}).get("names_completed") or 0 for l in open(sys.argv[1]) if "names_completed" in l))' $O/tn3_P/P_names_requests.jsonl); k=$(grep -c ^PASS $O/tn3_P/P_names.txt); n=$(cat $O/tn3_*/*_server.log | grep -ci panic)
st "level $l: 92f063c3 $(tail -1 $O/tn3_P/P_names.txt), PASS $k FAIL $f, names completed $c, panic lines $n"
[ "$(tail -1 $O/tn3_P/P_names.txt)" = "48 of 48" ] && [ "$f" = 0 ] && [ "$k" = 10 ] && [ "$c" -ge 5 ] && [ "$n" = 0 ] || { st "NOT MET"; exit 1; }
st TN3_MET

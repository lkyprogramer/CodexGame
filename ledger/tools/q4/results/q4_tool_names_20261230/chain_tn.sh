#!/usr/bin/env bash
# rules_tn.txt. usage: chain_tn.sh <commit>
source "$HOME/inkling-lab-v3/env.sh" > /dev/null 2>&1
cd "$LAB" || exit 1; O=runs/q4/conc; T=$O/tn.status; st() { echo "$(date -u +%FT%TZ) $*" >> $T; }
[ "$(cat runs/q4/.gpu-maintenance/owner)" = r29 ] || { st "not mine"; exit 1; }
B=$LAB/runs/q4/bin/astral-q4-$(echo "$1" | cut -c1-8); C=$LAB/runs/q4/bin/astral-q4-7d786405
python3 -IB scratch/conc/tn_http.py selftest > $O/tn.streamcheck.txt 2>&1 || { st "stream checks fail"; exit 1; }; st "stream checks $(grep -c ^PASS $O/tn.streamcheck.txt) pass"
if [ ! -x "$B" ]; then
  bash runs/q4/r29/build.sh tn "$1" > $O/tn.build.txt 2>&1; st "$(tail -1 $O/tn.build.txt)"
  cp -p runs/q4/r29/tn/rel/release/astral "$B" || { st "no binary"; exit 1; }
fi
guard > $O/tn.guard0.txt 2>&1 || { st "guard STOP"; exit 3; }
"$B" selftest > $O/tn.selftest.txt 2>&1; r=$?; st "selftest rc $r $(tail -1 $O/tn.selftest.txt)"; [ $r = 0 ] || exit 1
export RUNSH=$LAB/runs/q4/r29/run.preset3.sh
bash scratch/conc/gate_tn.sh tn_http "A|$C||namesrec" "P|$B||names,check" > /dev/null 2>&1; st "http rc $? $(tail -1 $O/tn_http/A_namesrec.txt) without, $(tail -1 $O/tn_http/P_names.txt) with; FAIL $(cat $O/tn_http/P_names.txt $O/tn_http/P_check.txt | grep -c ^FAIL)"
bash scratch/conc/gate_tn.sh tn_pi "A1|$C||pi" "P1|$B||pi" "P2|$B||pi" "A2|$C||pi" > /dev/null 2>&1; st "pi rc $?"
D=$O/tn_pi
{ for x in "A1 A2" "P1 P2" "A1 P1" "A2 P2"; do python3 -IB scratch/gov/same.py $D pi $x | grep same; python3 -IB scratch/n24/cmp.py $D pi $x | grep ' / '; done; } > $O/tn_pi.txt 2>&1
guard > $O/tn.guard1.txt 2>&1; r=$?; st "guard after rc $r"; [ $r = 0 ] || exit 3; st TN_DONE

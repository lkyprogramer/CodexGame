#!/usr/bin/env bash
# rules_prs2.txt (3) to (5), a queue item (timed): prs2.sh <engine file name> <sha256, first 16>
source "$HOME/inkling-lab-v3/env.sh" > /dev/null 2>&1
cd "$LAB" || exit 1; bash scratch/conc/qxs.sh "$1" "$2"; r=$?; echo "selftest rc $r: $(tail -1 runs/q4/conc/qxs/$1/selftest.txt)"; [ $r = 0 ] || exit $r
sed -e 's#^        lim) .*#&\n        prs2) { timeout 900 python3 -IB "$LAB/scratch/conc/http_prs.py" 127.0.0.1 18355 \&\& timeout 900 python3 -IB "$LAB/scratch/conc/http_prs2.py" 127.0.0.1 18355; } > "$R/$n"_prs2.txt 2>\&1;;#' scratch/conc/gate1.sh > scratch/conc/gate1.prs2.sh
grep -c 'prs2)' scratch/conc/gate1.prs2.sh
A=runs/q4/bin/astral-q4-1ddc96f8; P=runs/q4/bin/$1
RUNSH=$LAB/runs/q4/r29/run.preset3.sh bash scratch/conc/gate1.prs2.sh prs2_pi "A1|$A||pi" "P1|$P||check,prs2,pi" "P2|$P||pi" "A2|$A||pi"; r=$?; [ $r = 0 ] || exit $r
D=runs/q4/conc/prs2_pi
{ for x in "A1 A2" "P1 P2" "A1 P1" "A2 P2"; do python3 -IB scratch/gov/same.py $D pi $x | grep same; python3 -IB scratch/n24/cmp.py $D pi $x | grep ' / '; done; for x in check prs2; do echo "== $x"; grep -c PASS $D/P1_$x.txt; grep -iE 'FAIL|Traceback' $D/P1_$x.txt; done; grep -E 'panic|least' $D/STATUS; } > runs/q4/conc/prs2_pi.txt 2>&1; cat runs/q4/conc/prs2_pi.txt

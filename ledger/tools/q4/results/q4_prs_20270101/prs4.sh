#!/usr/bin/env bash
# rules_prs3.txt (3) to (5) again on what is left after #100 and #108 were taken out; reads prs4.go
source "$HOME/inkling-lab-v3/env.sh" > /dev/null 2>&1
cd "$LAB" || exit 1; read -r N H < runs/q4/conc/prs4.go || { echo "no go"; exit 1; }; [ "$N" = skip ] && { echo skipped; exit 0; }
bash scratch/conc/qxs.sh "$N" "$H"; r=$?; echo "selftest rc $r: $(tail -1 runs/q4/conc/qxs/$N/selftest.txt)"; [ $r = 0 ] || exit $r
sed -e 's#^        lim) .*#&\n        prs2) { timeout 900 python3 -IB "$LAB/scratch/conc/http_prs.py" 127.0.0.1 18355 \&\& timeout 900 python3 -IB "$LAB/scratch/conc/http_prs2.py" 127.0.0.1 18355; } > "$R/$n"_prs2.txt 2>\&1;;#' scratch/conc/gate1.sh > scratch/conc/gate1.prs3.sh
A=runs/q4/bin/astral-q4-0e0f3e70; P=runs/q4/bin/$N; V=${N##*-}
RUNSH=$LAB/runs/q4/conc/mx.run.sh bash scratch/conc/gate1.prs3.sh prs4_z10_$V "A1|$A||pi" "P1|$P||pi" "P2|$P||pi" "A2|$A||pi"; r=$?; [ $r = 0 ] || exit $r
RUNSH=$LAB/runs/q4/r29/run.preset3.sh bash scratch/conc/gate1.prs3.sh prs4_pre_$V "A1|$A||pi" "P1|$P||check,prs2,pi" "P2|$P||pi" "A2|$A||pi"; r=$?; [ $r = 0 ] || exit $r
for k in z10 pre; do D=runs/q4/conc/prs4_${k}_$V; echo "#### $k"; for x in "A1 A2" "P1 P2" "A1 P1" "A2 P2"; do python3 -IB scratch/gov/same.py $D pi $x | grep same; python3 -IB scratch/n24/cmp.py $D pi $x | grep ' / '; done; cat $D/*_one.txt 2> /dev/null; for x in check prs2; do [ -f $D/P1_$x.txt ] && { echo "== $x"; grep -c PASS $D/P1_$x.txt; grep -iE 'FAIL|Traceback' $D/P1_$x.txt; }; done; grep -E 'panic|least' $D/STATUS; done > runs/q4/conc/prs4_$V.txt 2>&1; cat runs/q4/conc/prs4_$V.txt

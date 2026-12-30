#!/usr/bin/env bash
# rules_m4x.txt. Runs beside the waiting QX2K item, which needs the GPU only when its files are there; no run starts later than 21:35Z.
cd "$HOME/inkling-lab-v3" || exit 1; T=runs/q4/conc/m4x.status; st() { echo "$(date -u +%FT%TZ) $*" >> $T; }
i=0; for e in 7d786405 92f063c3 92f063c3 7d786405; do i=$((i + 1)); n=m4x_$i
  { [ "$(date -u +%H%M)" -lt 2135 ] && ! grep -q ALL_DONE runs/q4/conc/qx2_dl.status; } || { st "too late for $n"; break; }
  sed "s#runs/q4/conc/m4c;#runs/q4/conc/$n;#" scratch/conc/m4c.sh > runs/q4/conc/$n.sh; grep -q "conc/$n;" runs/q4/conc/$n.sh || { st "script not as expected"; exit 1; }
  st "$n $e starts"; bash runs/q4/conc/$n.sh $e > runs/q4/conc/$n.out 2>&1; r=$?; st "$n $e rc $r $(tail -1 runs/q4/conc/$n/sum.txt)"; [ $r = 3 ] && { st "GUARD STOP"; exit 3; }; sleep 8
done; st M4X_DONE

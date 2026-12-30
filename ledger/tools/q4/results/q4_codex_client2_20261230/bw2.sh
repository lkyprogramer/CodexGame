#!/usr/bin/env bash
# The Pi A P P A run of chain_bw.sh once more. Written 2026-12-30 after the first run gave P1/A1 1.0116 (upper 1.0144, wanted <= 1.01), P2/A2 1.0009, P2/P1 0.9901.
# Rule, before this run: outputs the same in all four comparisons, A2/A1 and P2/P1 in 0.99-1.01, upper end of P1/A1 and of P2/A2 <= 1.01. Judged on this run alone.
# Missed again: no third run; the server path of the change is profiled and the difference explained or removed first.
source "$HOME/inkling-lab-v3/env.sh" > /dev/null 2>&1
cd "$LAB" || exit 1; T=runs/q4/conc/bw2.status; st() { echo "$(date -u +%FT%TZ) $*" >> $T; }
[ "$(cat runs/q4/.gpu-maintenance/owner)" = r29 ] || { st "not mine"; exit 1; }
B=$LAB/runs/q4/bin/astral-q4-dc564b4b; C=$LAB/runs/q4/bin/astral-q4-7d786405
guard > runs/q4/conc/bw2.guard0.txt 2>&1 || { st "guard STOP"; exit 3; }
RUNSH=$LAB/runs/q4/r29/run.preset3.sh bash scratch/conc/gate1.sh bw2_pi "A1|$C||pi" "P1|$B||pi" "P2|$B||pi" "A2|$C||pi" > /dev/null 2>&1; st "pi rc $?"
D=runs/q4/conc/bw2_pi
{ for x in "A1 A2" "P1 P2" "A1 P1" "A2 P2"; do python3 -IB scratch/gov/same.py $D pi $x | grep same; python3 -IB scratch/n24/cmp.py $D pi $x | grep ' / '; done; } > runs/q4/conc/bw2_pi.txt 2>&1
guard > runs/q4/conc/bw2.guard1.txt 2>&1; r=$?; st "guard after rc $r"; [ $r = 0 ] || exit 3; st BW2_DONE
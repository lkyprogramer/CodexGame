#!/usr/bin/env bash
# rules_mx.txt, a queue item. usage: chain_mx.sh <experts file> <pool MiB>
source "$HOME/inkling-lab-v3/env.sh" > /dev/null 2>&1
cd "$LAB" || exit 1; O=runs/q4/conc; T=$O/mx.status; st() { echo "$(date -u +%FT%TZ) $*" >> $T; }
[ "$(cat runs/q4/.gpu-maintenance/owner)" = r29 ] || { st "not mine"; exit 1; }
X=$(realpath -e "$1") && [[ "$2" =~ ^[0-9]+$ ]] || { st "usage"; exit 1; }
B=$LAB/runs/q4/bin/astral-q4-1ddc96f8; A=$LAB/runs/q4/bin/astral-q4-92f063c3; S=$LAB/runs/q4/r29/run.preset3.sh; R=$LAB/$O/mx.run.sh
case $(sha256sum $B) in 4712ef9d0a8d97ba*) ;; *) st "wrong binary"; exit 1;; esac
sed -e "s#^IQ=.*#IQ=\"$X\"#" -e "s#^export ASTRAL_REQUEST_LOG=#export ASTRAL_Q4_KVPOOL=$2\n&#" "$S" > "$R"
[ "$(diff "$S" "$R" | grep -c '^>')" = 2 ] && grep -q "KVPOOL=$2" "$R" || { st "run file not as expected"; exit 1; }
guard > $O/mx.guard0.txt 2>&1 || { st "guard STOP"; exit 3; }
"$B" selftest > $O/mx.selftest.txt 2>&1; r=$?; st "selftest rc $r $(tail -1 $O/mx.selftest.txt)"; [ $r = 0 ] || exit 1
RUNSH=$S bash scratch/conc/gate_tn.sh mx_pi "P1|$B||pi" "A1|$A||pi" "A2|$A||pi" "P2|$B||pi" > /dev/null 2>&1; r=$?; st "pi rc $r"; [ $r = 3 ] && exit 3
for x in "A1 A2" "P1 P2" "A1 P1" "A2 P2"; do python3 -IB scratch/gov/same.py $O/mx_pi pi $x | grep same; done > $O/mx_pi.txt 2>&1; st "same tokens: $(tr '\n' ';' < $O/mx_pi.txt | cut -c1-300)"
export TEXTS=$LAB/$O/m1_texts
RUNSH=$R bash scratch/conc/gate1.sh mx_load "M_x2|$B||check,m0:129+129" "M_1|$B||m0:170" "M_x2b|$B||m0:129+129" > /dev/null 2>&1; r=$?; st "loads rc $r"; [ $r = 3 ] && exit 3
python3 -IB scratch/conc/m0_all.py $O/mx_load > $O/mx_load.txt 2>&1
grep -q ' up free=' $O/mx_load/STATUS || { st "M does not start: $(grep 'not up' $O/mx_load/STATUS | head -1 | cut -c1-300)"; exit 1; }
st LOADS_DONE
D=$HOME/taskbench/runs/r29_mx; RUNSH=$R BIN=$B LEASE=r29 bash scratch/conc/v2_live_rs.sh "$D" "1 2 3 4 5" > $D.log 2>&1; r=$?; st "real rc $r"; [ $r = 3 ] && exit 3
guard > $O/mx.guard1.txt 2>&1 || { st "guard STOP"; exit 3; }; st MX_DONE

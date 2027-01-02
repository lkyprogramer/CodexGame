#!/usr/bin/env bash
# Waits for the running Inkling pass to end and the chain to hold, then runs N0-a (rules: n0a_rules.md).
source "$HOME/inkling-lab-v3/env.sh" > /dev/null 2>&1; cd "$HOME/inkling-lab-v3" || exit 1; # env.sh > /dev/null 2>&1
O=runs/q4/nemo/n0a; mkdir -p $O; S=$O/status; st() { echo "$(date -u +%FT%TZ) $*" >> $S; }
st WAIT
until tail -1 runs/q4/conc/tl2.status | grep -qE "HOLD before 8.E|STOP at"; do sleep 20; done
sleep 30
[ "$(cat runs/q4/.gpu-maintenance/owner)" = r29 ] || { st "STOP owner"; exit 1; }
u=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits); [ "$u" -lt 1500 ] || { st "STOP gpu in use: $u MiB"; exit 1; }
guard > $O/guard_before.txt 2>&1 || { st "STOP guard before"; exit 3; }
sha256sum runs/q4/bin/expert_bench > $O/binary.sha; uptime > $O/uptime.txt
B="$PWD/runs/q4/bin/expert_bench $(ls $PWD/models/nemochonk/*IQ3_XXS.gguf)"
r() { n=$1; shift; st "RUN $n"; (cd /tmp && timeout 1800 $B "$@") > $O/$n.jsonl 2> $O/$n.err; st "END $n rc $?"; }
r F1 --experts 32 --tokens 40 --pcie
r T1 --experts 32 --tokens 40 --pcie --tiles
r T2 --experts 32 --tokens 40 --pcie --tiles
r F2 --experts 32 --tokens 40 --pcie
r Twide --experts 32 --tokens 40 --tiles --wide
r Fsmall --experts 32 --tokens 40 --small-pages
r Tsmall --experts 32 --tokens 40 --tiles --small-pages
r Flock --experts 8 --tokens 5 --max-threads 1 --lock-gib 31
r Freg --experts 8 --tokens 5 --max-threads 1 --register-gib 31
guard > $O/guard_after.txt 2>&1 || { st "STOP guard after"; exit 3; }
st N0A_DONE

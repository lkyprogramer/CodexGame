#!/usr/bin/env bash
# After the references: N0-a part 2 (rules: n0a2_rules.md).
source "$HOME/inkling-lab-v3/env.sh" > /dev/null 2>&1; cd "$HOME/inkling-lab-v3" || exit 1
O=runs/q4/nemo/n0a2; mkdir -p $O; S=$O/status; st() { echo "$(date -u +%FT%TZ) $*" >> $S; }
st WAIT
until tail -1 runs/q4/nemo/n0b1/status | grep -qE "N0B1_DONE|STOP|END convert rc [1-9]"; do sleep 20; done
tail -1 runs/q4/nemo/n0b1/status | grep -q "STOP guard" && { st "STOP driver guard"; exit 3; }
sleep 30
[ "$(cat runs/q4/.gpu-maintenance/owner)" = r29 ] || { st "STOP owner"; exit 1; }
u=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits); [ "$u" -lt 1500 ] || { st "STOP gpu in use: $u MiB"; exit 1; }
guard > $O/guard_before.txt 2>&1 || { st "STOP guard before"; exit 3; }
sha256sum runs/q4/bin/expert_bench2 > $O/binary.sha
B="$PWD/runs/q4/bin/expert_bench2 $(ls $PWD/models/nemochonk/*IQ3_XXS.gguf)"
r() { n=$1; shift; st "RUN $n"; (cd /tmp && timeout 1800 $B --experts 32 --tokens 200 --pcie --both-only "$@") > $O/$n.jsonl 2> $O/$n.err; st "END $n rc $?"; }
r T1 --tiles; r F1; r F2; r T2 --tiles
guard > $O/guard_after.txt 2>&1 || { st "STOP guard after"; exit 3; }
st N0A2_DONE

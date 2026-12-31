#!/usr/bin/env bash
# GPU self-test of an engine file, a queue item: qxs.sh <engine file name> <sha256, first 16>
source "$HOME/inkling-lab-v3/env.sh" > /dev/null 2>&1
cd "$LAB" || exit 1; O=$LAB/runs/q4/conc/qxs/$1; mkdir -p $O
[ "$(cat runs/q4/.gpu-maintenance/owner)" = r29 ] && [ "$(systemctl is-active openclaw-qwen38-next.service)" = inactive ] || { echo "not mine, or production runs"; exit 1; }
sha256sum runs/q4/bin/$1 | grep -q "^$2" || { echo "wrong file"; exit 1; }
guard > $O/guard0.txt 2>&1 || exit 3
timeout 1500 runs/q4/bin/$1 selftest > $O/selftest.txt 2>&1; r=$?; echo "selftest rc $r" > $O/STATUS
guard > $O/guard1.txt 2>&1 || exit 3
exit $r

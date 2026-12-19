#!/usr/bin/env bash
# v3.0.483 G3: starts the first Qwen4 block as soon as all 24 tasks are validated
G=$HOME/glimmer/g3; L=$HOME/glimmer/logs/val4.txt; C=$HOME/glimmer/logs/chain1.txt
while ! grep -q VAL4_DONE $L; do sleep 2; done
[ "$(grep -c '^VALID' $L)" = 24 ] || { echo "CHAIN_STOP $(grep -c '^VALID' $L) valid" >> $C; exit 1; }
cp $HOME/glimmer/g3src/block.sh $HOME/glimmer/g3src/g3_sum.py $G/bin/; (cd $G && find spring ts -type f -not -path '*/node_modules/*' -print0 | sort -z | xargs -0 sha256sum > tasks.sha256)
echo "start $(date +%T)" >> $C
exec bash $G/bin/block.sh qwen $G/run $(python3 -c "
import json,random,sys; t=sorted(json.load(open(sys.argv[1]))); random.Random(1).shuffle(t); print(*[x+'.high.r1' for x in t])" $G/index.json) >> $C 2>&1

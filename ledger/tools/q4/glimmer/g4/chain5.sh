#!/usr/bin/env bash
# v3.0.484: the rest of chain4 (same blocks, order and seeds), with a pause before the last Glimmer block: llama.cpp returned a 500 for two more malformed tool calls
# (s01 r1, t04 r2). These two attempts are repeated with the fixed parser; every other reply is parsed as before. usage: chain5.sh <pid of the block that is still grading>
G=$HOME/glimmer/g3; R=$G/run_x; cd $G || exit 1
while [ -n "$1" ] && kill -0 $1 2>/dev/null; do sleep 2; done
sha256sum -c --quiet tasks.sha256 || { echo "CHAIN5_STOP tasks changed" >> $R/blocks.txt; exit 1; }; (cd bin && sha256sum -c --quiet ../bin.sha256) || { echo "CHAIN5_STOP harness changed" >> $R/blocks.txt; exit 1; }
order() { python3 -c "
import json,random,sys; t=sorted(json.load(open('$G/index.json'))); random.Random(int(sys.argv[1])).shuffle(t); print(*[x+sys.argv[2] for x in t])" $1 $2; }
block() { local n=0 rc; while :; do bash bin/block.sh "$@"; rc=$?; [ $rc -eq 0 ] && return; [ $rc -eq 3 ] && { echo "CHAIN5_STOP driver guard" >> $R/blocks.txt; exit 3; }; grep -q "WRONG EFFORT" $R/$1/serve.*/run.txt && { echo "CHAIN5_STOP effort" >> $R/blocks.txt; exit 1; }; n=$((n+1)); [ $n -ge 12 ] && { echo "CHAIN5_STOP $1 rc $rc" >> $R/blocks.txt; exit 1; }; sleep 300; done; }
block qwen $R $(order 104 .xhigh.r2); block qwen $R $(order 105 .xhigh.r3); echo QWEN_ALL_DONE >> $R/blocks.txt
until [ -e $HOME/glimmer/g4/patch2.ok ]; do sleep 5; done
mkdir -p $R/void; for x in s01-payment-module.xhigh.r1 t04-mtime-reparse.xhigh.r2; do mv $R/glimmer/$x $R/void/; done
block glimmer $R $(order 106 .xhigh.r3) s01-payment-module.xhigh.r1 t04-mtime-reparse.xhigh.r2
echo CHAIN5_DONE >> $R/blocks.txt

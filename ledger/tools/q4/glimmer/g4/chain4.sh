#!/usr/bin/env bash
# v3.0.484: all 24 tasks x 3 at xhigh for both arms, fresh, after every fix. Block order Q G G Q Q G; the seeds are fixed here before the first attempt.
G=$HOME/glimmer/g3; R=$G/run_x; cd $G || exit 1; mkdir -p $R
sha256sum -c --quiet tasks.sha256 || { echo "CHAIN4_STOP tasks changed" >> $R/blocks.txt; exit 1; }; (cd bin && sha256sum -c --quiet ../bin.sha256) || { echo "CHAIN4_STOP harness changed" >> $R/blocks.txt; exit 1; }
order() { python3 -c "
import json,random,sys; t=sorted(json.load(open('$G/index.json'))); random.Random(int(sys.argv[1])).shuffle(t); print(*[x+sys.argv[2] for x in t])" $1 $2; }
block() { local n=0 rc; while :; do bash bin/block.sh "$@"; rc=$?; [ $rc -eq 0 ] && return; [ $rc -eq 3 ] && { echo "CHAIN4_STOP driver guard" >> $R/blocks.txt; exit 3; }; grep -q "WRONG EFFORT" $R/$1/serve.*/run.txt && { echo "CHAIN4_STOP effort" >> $R/blocks.txt; exit 1; }; n=$((n+1)); [ $n -ge 12 ] && { echo "CHAIN4_STOP $1 rc $rc" >> $R/blocks.txt; exit 1; }; sleep 300; done; }
block qwen $R $(order 101 .xhigh.r1); block glimmer $R $(order 102 .xhigh.r1); block glimmer $R $(order 103 .xhigh.r2); block qwen $R $(order 104 .xhigh.r2); block qwen $R $(order 105 .xhigh.r3); block glimmer $R $(order 106 .xhigh.r3)
echo CHAIN4_DONE >> $R/blocks.txt

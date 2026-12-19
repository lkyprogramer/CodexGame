#!/usr/bin/env bash
# v3.0.483 G3: s02 regraded with both 409 codes accepted, then the remaining passes: high G2 Q2 Q3 G3, xhigh (8 hard tasks) Q1 G1 G2 Q2 Q3 G3
G=$HOME/glimmer/g3; S=$HOME/glimmer/g3src; R=$G/run; cd $G || exit 1; T=spring/s02-partial-refund
cp $S/hidden/refund/HiddenRefundTest.java $T/hidden/spring-boot-payment/src/test/java/cn/javastack/springboot/payment/hidden/HiddenRefundTest.java
python3 -I bin/g3.py validate $T 1 | tee $HOME/glimmer/logs/val5.txt; grep -q '^VALID' $HOME/glimmer/logs/val5.txt || { echo "CHAIN3_STOP s02 invalid" >> $R/blocks.txt; exit 1; }
for a in qwen glimmer; do D=$R/$a/s02-partial-refund.high.r1; cp -r $T/repo $D/w; (cd $D/w && git init -q && git add -A && git -c user.name=dev -c user.email=dev@localhost commit -qm base && git apply ../diff.patch) || { echo "CHAIN3_STOP apply $a" >> $R/blocks.txt; exit 1; }; python3 -I bin/g3.py grade $D; done
(find spring ts -type f -not -path '*/node_modules/*' -print0 | sort -z | xargs -0 sha256sum > tasks.sha256)
order() { python3 -c "
import json,os,random,sys; p=json.load(open('$G/index.json')); t=sorted(x for x in p if sys.argv[3]=='all' or json.load(open(p[x]+'/task.json'))['hard']); random.Random(int(sys.argv[1])).shuffle(t); print(*[x+sys.argv[2] for x in t])" $1 $2 $3; }
block() { local n=0 rc; while :; do bash bin/block.sh "$@"; rc=$?; [ $rc -eq 0 ] && return; [ $rc -eq 3 ] && { echo "CHAIN3_STOP driver guard" >> $R/blocks.txt; exit 3; }; n=$((n+1)); [ $n -ge 12 ] && { echo "CHAIN3_STOP $1 rc $rc" >> $R/blocks.txt; exit 1; }; sleep 300; done; }
block glimmer $R $(order 3 .high.r2 all); block qwen $R $(order 4 .high.r2 all); block qwen $R $(order 5 .high.r3 all); block glimmer $R $(order 6 .high.r3 all); echo HIGH_DONE >> $R/blocks.txt
block qwen $R $(order 7 .xhigh.r1 hard); block glimmer $R $(order 8 .xhigh.r1 hard) $(order 9 .xhigh.r2 hard); block qwen $R $(order 10 .xhigh.r2 hard) $(order 11 .xhigh.r3 hard); block glimmer $R $(order 12 .xhigh.r3 hard)
echo CHAIN3_DONE >> $R/blocks.txt

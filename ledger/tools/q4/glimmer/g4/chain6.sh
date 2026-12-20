#!/usr/bin/env bash
# v3.0.484: one rule for both arms: an attempt that the server ended because of a malformed tool call is voided and repeated.
# Qwen4 had one (t09 r2, "invalid function/parameter markup"); it is repeated here on the unchanged production engine, before chain5 goes on with Glimmer.
G=$HOME/glimmer/g3; R=$G/run_x; X=t09-daemon-incidents.xhigh.r2; cd $G || exit 1
bad() { grep -qaE '"errorMessage":"(tool call [0-9]+|The model produced output that does not match)' $1/sessions/*.jsonl; }
mkdir -p $R/void; n=0
while bad $R/qwen/$X; do
  n=$((n+1)); [ $n -gt 3 ] && { echo "CHAIN6_STOP still malformed" >> $R/blocks.txt; exit 1; }
  mv $R/qwen/$X $R/void/qwen.$X.$n; bash bin/block.sh qwen $R $X || { echo "CHAIN6_STOP block" >> $R/blocks.txt; exit 1; }
done
echo "QWEN_REPEAT_DONE $n" >> $R/blocks.txt
cp -p $HOME/glimmer/g4/llama-server $HOME/glimmer/g4/llama-server.p1 && cp $HOME/glimmer/g4/llama-server.p2 $HOME/glimmer/g4/llama-server || { echo "CHAIN6_STOP binary" >> $R/blocks.txt; exit 1; }
touch $HOME/glimmer/g4/patch2.ok

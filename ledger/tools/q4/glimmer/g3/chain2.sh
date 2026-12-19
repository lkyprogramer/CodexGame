#!/usr/bin/env bash
# v3.0.483 G3: after the first Qwen4 pass: t09 regraded with the corrected key, t02 and t08 (prompt completed) run again, then Glimmer's first pass
G=$HOME/glimmer/g3; S=$HOME/glimmer/g3src; R=$G/run; cd $G || exit 1
cp $S/block.sh $S/g3.py $S/g3_sum.py bin/; mkdir -p keep; for t in t02-marker-cache t08-query-pool; do cp ts/$t/types_base.json keep/$t.json; done
python3 -I $S/build_ts.py $HOME/glimmer/src/codex-java-lsp-mcp $G/ts.new || exit 1
for t in t02-marker-cache t08-query-pool t09-daemon-incidents; do cp ts.new/$t/prompt.md ts.new/$t/task.json ts/$t/; done; chmod -R u+w ts.new; rm -rf ts.new
(find spring ts -type f -not -path '*/node_modules/*' -print0 | sort -z | xargs -0 sha256sum > tasks.sha256)
mkdir -p $R/superseded; for t in t02-marker-cache t08-query-pool; do mv $R/qwen/$t.high.r1 $R/superseded/; done
D=$R/qwen/t09-daemon-incidents.high.r1; cp -r ts/t09-daemon-incidents/repo $D/w; (cd $D/w && git init -q && git add -A && git -c user.name=dev -c user.email=dev@localhost commit -qm base && git apply ../diff.patch); python3 -I bin/g3.py grade $D
order() { python3 -c "
import json,random,sys; t=sorted(json.load(open('$G/index.json'))); random.Random(int(sys.argv[1])).shuffle(t); print(*[x+sys.argv[2] for x in t])" $1 $2; }
bash bin/block.sh qwen $R t02-marker-cache.high.r1 t08-query-pool.high.r1
bash bin/block.sh glimmer $R $(order 2 .high.r1)
echo CHAIN2_DONE >> $R/blocks.txt

#!/usr/bin/env bash
# KV-3 quality gate: the evaluation items (generated tasks with exact answers, evalset.py) sent by 4 clients at once, a quarter each.
# usage: kv3_eval.sh <items.jsonl> <url> <out prefix> [nothink|greedy]
set -u
E="$HOME/inkling-lab-v3/scratch/evalset"; I=${1:?}; U=${2:?}; O=${3:?}; M=${4:-nothink}
rm -f "$O".[0-3].jsonl
for k in 0 1 2 3; do
  awk -v k=$k 'NR % 4 == k' "$I" > "$O.items.$k"
  python3 -IB "$E/evalset_run.py" "$U" "$O.items.$k" "$O.$k.jsonl" --mode "$M" --max-tokens 3000 > /dev/null 2>&1 &
done
wait
rm -f "$O".items.[0-3]
cat "$O".[0-3].jsonl > "$O.jsonl" && rm -f "$O".[0-3].jsonl
python3 -IB - "$O.jsonl" <<'PY'
import collections, json, sys
r = [json.loads(l) for l in open(sys.argv[1])]
g = collections.Counter(x["grade"] for x in r)
print("items %d pass %d fail %d unknown %d error %d tokens %d" % (len(r), g["pass"], g["fail"], g["unknown"], g["error"], sum(x["completion_tokens"] or 0 for x in r)))
PY

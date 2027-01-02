#!/usr/bin/env bash
# After N0-a: zero columns and the Basalt-Ada reference (rules: n0b1_rules.md).
source "$HOME/inkling-lab-v3/env.sh" > /dev/null 2>&1; cd "$HOME/inkling-lab-v3" || exit 1
O=$PWD/runs/q4/nemo/n0b1; mkdir -p $O; S=$O/status; st() { echo "$(date -u +%FT%TZ) $*" >> $S; }
X=$PWD/ext/nemo; L=$X/llama; M=$(ls $PWD/models/nemochonk/*IQ3_XXS.gguf); T=$(ls $PWD/models/nemochonk/mtp*.gguf); P=$PWD/models/nemochonk/basalt-iq3xxs.basalt
st WAIT
until tail -1 runs/q4/nemo/n0a/status 2>/dev/null | grep -qE "N0A_DONE|STOP"; do sleep 15; done
tail -1 runs/q4/nemo/n0a/status | grep -q N0A_DONE || { st "STOP n0a"; exit 1; }
cat $L/src/llama-graph.cpp $L/src/llama-model.cpp > $O/t_cpp.txt; cat $L/docs/*.md $L/README.md > $O/t_docs.txt; cat $L/gguf-py/gguf/*.py > $O/t_py.txt
for t in cpp docs py; do st "ZEROS $t"; timeout 3600 taskset -c 0-15 $X/zeros $M $O/t_$t.txt 2048 16 > $O/zeros_$t.jsonl 2> $O/zeros_$t.err; st "END zeros $t rc $?"; done
if [ ! -s $P ]; then st CONVERT; nice -n 5 $X/basalt/rel/.venv/bin/python $X/basalt/srctools/tools/convert/convert.py --gguf $M --drafter $T --no-vision --out $P > $O/convert.log 2>&1; r=$?; st "END convert rc $r"; [ $r = 0 ] || exit 1; fi
guard > $O/guard_before.txt 2>&1 || { st "STOP guard before"; exit 3; }
export CUDA_VISIBLE_DEVICES=0; B=$X/basalt/rel/bin
$B/basalt-bench --hardware > $O/hardware.txt 2>&1
for a in "spec0|--spec 0" "mtp|"; do n=${a%%|*}; st "BENCH $n"
  timeout 5400 $B/basalt-bench --model $P -p 8192,32768,131072,200000 -t conv,struct,prose -r 3 ${a#*|} --logs $O/logs_$n -o json -- --kv fp8 --max-context 204800 > $O/bench_$n.json 2> $O/bench_$n.err; st "END bench $n rc $?"
  guard > $O/guard_$n.txt 2>&1 || { st "STOP guard $n"; exit 3; }
done
for a in "spec0|--spec 0" "mtp|"; do n=${a%%|*}; st "DEEP $n"
  setsid $B/basalt serve $P --host 127.0.0.1 --port 18355 --kv fp8 --max-context 204800 ${a#*|} > $O/serve_$n.log 2>&1 < /dev/null & W=$!
  ok=0; for _ in $(seq 120); do curl -sf -m 5 http://127.0.0.1:18355/health 2>/dev/null | grep -qE '"loaded": ?true' && { ok=1; break; }; kill -0 $W 2>/dev/null || break; sleep 5; done
  if [ $ok = 1 ]; then timeout 3600 python3 -I scratch/nemo/deep.py 18355 $O/deep_$n.jsonl $L 2 8192 32768 131072 195000 > $O/deep_$n.out 2>&1; st "END deep $n rc $?"; else st "deep $n: no start"; fi
  kill -TERM -$W 2>/dev/null; for _ in $(seq 60); do [ "$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits)" -lt 1024 ] && break; sleep 2; done; kill -KILL -$W 2>/dev/null
done
guard > $O/guard_after.txt 2>&1 || { st "STOP guard after"; exit 3; }
st N0B1_DONE

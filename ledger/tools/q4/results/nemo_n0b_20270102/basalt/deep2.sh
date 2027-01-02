#!/usr/bin/env bash
# After the column kernel: the two writing tests near 200K that were refused in n0b1 (prompt 212,7xx tokens > 204,800). Same script, shorter text.
source "$HOME/inkling-lab-v3/env.sh" > /dev/null 2>&1; cd "$HOME/inkling-lab-v3" || exit 1
O=$PWD/runs/q4/nemo/n0b1; S=$O/status2; st() { echo "$(date -u +%FT%TZ) $*" >> $S; }
X=$PWD/ext/nemo; L=$X/llama; P=$PWD/models/nemochonk/basalt-iq3xxs.basalt; B=$X/basalt/rel/bin; export CUDA_VISIBLE_DEVICES=0
st WAIT
until tail -1 runs/q4/nemo/cols/status | grep -qE "COLS_DONE|STOP"; do sleep 20; done
tail -1 runs/q4/nemo/cols/status | grep -q "STOP driver" && { st "STOP driver guard"; exit 3; }
sleep 20; u=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits); [ "$u" -lt 1500 ] || { st "STOP gpu in use: $u MiB"; exit 1; }
guard > $O/guard2_before.txt 2>&1 || { st "STOP guard before"; exit 3; }
for a in "spec0|--spec 0" "mtp|"; do n=${a%%|*}; st "DEEP $n"
  setsid $B/basalt serve $P --host 127.0.0.1 --port 18355 --kv fp8 --max-context 204800 ${a#*|} > $O/serve2_$n.log 2>&1 < /dev/null & W=$!
  ok=0; for _ in $(seq 120); do curl -sf -m 5 http://127.0.0.1:18355/health 2>/dev/null | grep -qE '"loaded": ?true' && { ok=1; break; }; kill -0 $W 2>/dev/null || break; sleep 5; done
  if [ $ok = 1 ]; then timeout 3600 python3 -I scratch/nemo/deep.py 18355 $O/deep2_$n.jsonl $L 2 180000 > $O/deep2_$n.out 2>&1; st "END deep $n rc $?"; else st "deep $n: no start"; fi
  kill -TERM -$W 2>/dev/null; for _ in $(seq 60); do [ "$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits)" -lt 1024 ] && break; sleep 2; done; kill -KILL -$W 2>/dev/null
done
guard > $O/guard2_after.txt 2>&1 || { st "STOP guard after"; exit 3; }
st DEEP2_DONE

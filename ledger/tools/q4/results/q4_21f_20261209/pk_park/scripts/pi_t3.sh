set -e
cd ~/pi/work/t2
L=/home/hhtele/qwen4-prod/logs/requests.jsonl
show() { tail -n +$(($1+1)) $L | python3 -I -c "
import sys, json
for l in sys.stdin:
    o = json.loads(l)
    if o['event'] == 'request_end':
        d = o['data']; print(o['request_id'], d['prompt_tokens'], d.get('reuse'), d.get('reused_tokens'), d.get('park'), round(d.get('park_ms') or 0,1), d.get('parked'), d['finish'], 'first', round(d.get('first_ms') or 0), 'prefill', round(d.get('prefill_ms') or 0), 'dec', round(d.get('decode_ms') or 0), 'out', d.get('worker_enqueued_tokens'))
"; }
N=$(wc -l < $L); T0=$(date +%s)
timeout 1800 ~/pi/bin/pi -p -c --session-dir ~/pi/work/t2/.sessions "Run two scouts in parallel with the subagent tool: one finds every function defined in ./src, the other finds every import statement in ./src. Then combine their findings into a short list." > out3.txt 2>&1; echo rc3=$? wall3=$(( $(date +%s) - T0 ))
tail -n 10 out3.txt; show $N
N=$(wc -l < $L); T0=$(date +%s)
timeout 2400 ~/pi/bin/pi -p -c --session-dir ~/pi/work/t2/.sessions "Read big.txt completely once more with the read tool (increasing offsets until the end) and then tell me the title of its last section." > out4.txt 2>&1; echo rc4=$? wall4=$(( $(date +%s) - T0 ))
tail -n 6 out4.txt; show $N
ls -la .sessions/*/ 2>/dev/null | tail -3; grep -c '"type":"compaction"' .sessions/*/*.jsonl 2>/dev/null || true

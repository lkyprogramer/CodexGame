set -e
cd ~/pi/work/t2
python3 -I -c "
c = open('/home/hhtele/inkling-lab-v3/runs/t17/inputs/corpus.txt').read()
open('big2.txt', 'w').write(c[480000:900000])
"
L=/home/hhtele/qwen4-prod/logs/requests.jsonl
N=$(wc -l < $L); T0=$(date +%s)
timeout 2400 ~/pi/bin/pi -p -c --session-dir ~/pi/work/t2/.sessions "big2.txt is a different file. You must read ALL of it with the read tool, chunk by chunk with increasing offsets until the tool reports the end; do not use grep, tail or bash for this. Afterwards name the first and the last section heading of big2.txt." > out5.txt 2>&1; echo rc5=$? wall5=$(( $(date +%s) - T0 ))
tail -n 6 out5.txt
tail -n +$((N+1)) $L | python3 -I -c "
import sys, json
for l in sys.stdin:
    o = json.loads(l)
    if o['event'] == 'request_end':
        d = o['data']; print(o['request_id'], d['prompt_tokens'], d.get('reuse'), d.get('reused_tokens'), d.get('park'), round(d.get('park_ms') or 0,1), d.get('parked'), d['finish'], 'first', round(d.get('first_ms') or 0), 'prefill', round(d.get('prefill_ms') or 0), 'dec', round(d.get('decode_ms') or 0), 'out', d.get('worker_enqueued_tokens'))
    elif o['event'] not in ('request_prompt', 'request_queued'):
        print('EV', o['event'], str(o.get('data'))[:200])
"
grep -o '"type":"compaction"[^}]\{0,200\}' .sessions/*/*.jsonl | cut -c1-300 | tail -2 || true

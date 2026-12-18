set -e
mkdir -p ~/pi/work/t2/src && cd ~/pi/work/t2
python3 -I - <<'EOF'
c = open("/home/hhtele/inkling-lab-v3/runs/t17/inputs/corpus.txt").read()
open("big.txt", "w").write(c[:480000])
open("src/alpha.py", "w").write("def parse_header(b):\n    return b[:4]\n")
open("src/beta.py", "w").write("def checksum_frame(frame):\n    return sum(frame) & 0xFFFF\n")
open("src/gamma.py", "w").write("from beta import checksum_frame\n\ndef send(f):\n    return checksum_frame(f)\n")
EOF
L=/home/hhtele/qwen4-prod/logs/requests.jsonl
show() { tail -n +$(($1+1)) $L | python3 -I -c "
import sys, json
for l in sys.stdin:
    o = json.loads(l)
    if o['event'] == 'request_end':
        d = o['data']; print(o['request_id'], d['prompt_tokens'], d.get('reuse'), d.get('reused_tokens'), d.get('park'), round(d.get('park_ms') or 0,1), d.get('parked'), d['finish'], 'first', round(d.get('first_ms') or 0), 'prefill', round(d.get('prefill_ms') or 0), 'out', d.get('worker_enqueued_tokens'))
"; }
N=$(wc -l < $L); T0=$(date +%s)
timeout 1800 ~/pi/bin/pi -p --session-dir ~/pi/work/t2/.sessions "Read big.txt completely: call the read tool repeatedly with increasing offsets until you reach the end of the file (do not skip any part). Then tell me in one sentence what the document is about and how many top-level sections it has." > out1.txt 2>&1; echo rc1=$? wall1=$(( $(date +%s) - T0 ))
tail -n 5 out1.txt; show $N
N=$(wc -l < $L); T0=$(date +%s)
timeout 1800 ~/pi/bin/pi -p -c --session-dir ~/pi/work/t2/.sessions "Use the subagent tool with the scout agent to find which file in ./src defines the checksum function and which file calls it. Then, using both the scout's findings and what you read in big.txt earlier, answer in two sentences." > out2.txt 2>&1; echo rc2=$? wall2=$(( $(date +%s) - T0 ))
tail -n 8 out2.txt; show $N

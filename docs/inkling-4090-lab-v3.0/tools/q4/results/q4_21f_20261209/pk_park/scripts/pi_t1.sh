set -e
mkdir -p ~/pi/work/t1 && cd ~/pi/work/t1
cat > calc.py <<'EOF'
def mean(xs):
    return sum(xs) / len(xs) + 1

def median(xs):
    s = sorted(xs)
    n = len(s)
    return s[n // 2]
EOF
cat > test_calc.py <<'EOF'
from calc import mean, median
assert mean([1, 2, 3]) == 2
assert median([1, 2, 3, 4]) == 2.5
assert median([3, 1, 2]) == 2
print("ok")
EOF
L=/home/hhtele/qwen4-prod/logs/requests.jsonl; N=$(wc -l < $L)
T0=$(date +%s.%N)
timeout 900 ~/pi/bin/pi -p --no-session "Fix the bugs in calc.py so that python3 test_calc.py prints ok. Run the test to confirm." > out.txt 2>&1; echo rc=$?
echo wall=$(echo "$(date +%s.%N) - $T0" | python3 -c "print(round(eval(input()),1))")
tail -n 15 out.txt; python3 test_calc.py
tail -n +$((N+1)) $L | python3 -I -c "
import sys, json
for l in sys.stdin:
    o = json.loads(l)
    if o['event'] == 'request_end':
        d = o['data']; print(o['request_id'], d['prompt_tokens'], d.get('reuse'), d.get('reused_tokens'), d.get('park'), d['finish'], round(d.get('first_ms') or 0), round(d.get('prefill_ms') or 0), round(d.get('decode_ms') or 0), d.get('worker_enqueued_tokens'))
"
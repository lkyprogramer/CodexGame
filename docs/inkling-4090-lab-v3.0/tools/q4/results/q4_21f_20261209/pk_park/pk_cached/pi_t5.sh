set -e
rm -rf ~/pi/work/t5 && mkdir -p ~/pi/work/t5 && cd ~/pi/work/t5
printf 'def add(a, b):\n    return a - b\n' > m.py
S=~/pi/work/t5/.sessions
timeout 600 ~/pi/bin/pi -p --session-dir $S 'Read m.py and tell me what is wrong, in one sentence.' > o1.txt 2>&1; echo rc1=$?
timeout 600 ~/pi/bin/pi -p -c --session-dir $S 'Fix it with the edit tool.' > o2.txt 2>&1; echo rc2=$?
timeout 600 ~/pi/bin/pi -p -c --session-dir $S 'Show the final file content.' > o3.txt 2>&1; echo rc3=$?
tail -n 3 o3.txt
python3 -I - $S <<'EOF'
import sys, json, glob
for f in sorted(glob.glob(sys.argv[1] + '/**/*.jsonl', recursive=True)):
    for l in open(f):
        o = json.loads(l)
        m = o.get('message') or {}
        u = m.get('usage')
        if m.get('role') == 'assistant' and u: print('input', u.get('input'), 'cacheRead', u.get('cacheRead'), 'output', u.get('output'), 'total', u.get('totalTokens'))
EOF

import os
L=os.path.expanduser('~/inkling-lab-v3/')
s=open(L+'scratch/sched/q4_sched_http.sh').read()
a='wait $XP\n'
assert s.count(a)==1
add=a+r'''# KV-2: three pi clients at once: the main session, which hands out three scouts in parallel, and two new sessions.
ASK='Find every line in http/client.py whose code raises IncompleteRead (not comments). Read the file, then answer with the line numbers and the method each one is in.'
pi_ p5 1 'Use the subagent tool in parallel mode with three scout tasks at the same time: (1) find every line in http/client.py whose code raises IncompleteRead, (2) list the public classes of http/cookies.py, (3) list the public functions of email/quoprimime.py. When all three are back, answer with the line numbers of (1) first, then (2) and (3).' &
P5=$!
sleep 3
pi_ p6 0 "$ASK" &
P6=$!
sleep 1
pi_ p7 0 "$ASK Also say in one sentence what _read_chunked does when the length line is not a number." &
P7=$!
wait $P5 $P6 $P7
for p in p5 p6 p7; do python3 -IB - "$O" $p <<'PY' >> "$S"
import re, sys
o, p = sys.argv[1:]
want = set(open(o + "/b5.code").read().split())
got = set(re.findall(r"\d+", open("%s/out_%s.txt" % (o, p), errors="replace").read()))
print("%s names the IncompleteRead lines %s: %s" % (p, ",".join(sorted(want)), "PASS" if want and want <= got else "FAIL missing %s" % sorted(want - got)))
PY
done
'''
s=s.replace(a,add)
open(L+'scratch/kv2/sched_http2.sh','w').write(s)
print(os.path.exists(L+'scratch/pa_fixtures.py'))

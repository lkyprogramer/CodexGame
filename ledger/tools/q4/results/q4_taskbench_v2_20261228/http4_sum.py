"""r28: the HTTP gate of 52f00d6 (A) and 37de801 (B), A B B A: checks, and time to the first token of requests that are alike in every run"""
import glob, os, re, statistics as st
G = os.path.expanduser('~/inkling-lab-v3/runs/q4/gov/')
S = {}
for d in ('r28h1A', 'r28h2B', 'r28h3B', 'r28h4A'):
    t = open(G + d + '/http_sum.txt').read(); w = open(G + d + '/WRAP.txt').read(); h = open(G + d + '/http.txt').read(); e = open(G + d + '/env_diff.txt').read()
    print(d, 'gate', re.findall(r'gate (rc=\d+)', w), 'checks PASS', len(re.findall(r'\bPASS', t)), 'FAIL', len(re.findall(r'\bFAIL', t)), re.findall(r'all steps rc=0: \w+', t), re.findall(r'panic\|error lines: \d+', t), 'guard', re.findall(r'guard \w+ rc=\d+', h), 'env lines', len(e.split('\n')) - 1)
    for step, body in re.findall(r'^(\w+) rc=\d+ wall=[\d.]+ s requests .*\n((?:  #.*\n)*)', t, re.M):
        for m in re.finditer(r'#(\d+)\s+(\S+)\s+prompt\s+(\d+) reused\s+(\d+).*?prefill\s+(\d+) ms first\s+(\d+) ms gen\s+(\d+)\s+(\d+) tok/s', body):
            n, kind, p, r, pf, first, gen, tps = m.groups(); new = int(p) - int(r)
            c = 'cold 100K+' if new > 90000 else 'append 8K-50K' if new > 8000 else 'cold 6K-10K' if kind == 'cold' and new > 6000 else 'append < 1K' if new < 1000 and kind != 'cold' else None
            if c: S.setdefault(c, {}).setdefault(d[-1], []).append((int(first), new, int(pf)))
for c in sorted(S):
    print(c, {a: 'n %d, first token median %.0f ms, prefill %.0f tok/s' % (len(v), st.median(x[0] for x in v), sum(x[1] for x in v) / max(1, sum(x[2] for x in v)) * 1e3) for a, v in sorted(S[c].items())})

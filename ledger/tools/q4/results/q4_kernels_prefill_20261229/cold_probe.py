#!/usr/bin/env python3
"""r29 step 3: cold prompts of natural text (nothing cached), each followed by a short turn on top of it (state continuity). One JSON line per request.
usage: cold_probe.py run <port> <reps> <out.jsonl> | cmp <dir> <base arm> <arm> ...   (files <n>.<arm>.jsonl)"""
import glob, hashlib, http.client, json, random, sys, time
SIZES = (2000, 8000, 32000, 128000, 200000)
def run(port, reps, out):
    src = ''.join(open(f, errors='replace').read() for f in sorted(glob.glob('/usr/lib/python3*/[a-z]*.py')) + sorted(f for f in glob.glob('/usr/lib/python3*/[a-z]*/*.py') if not any(x in f for x in ('/encodings/', '/test', '/idlelib/', 'pydoc_data', 'dist-packages', 'site-packages')))[:400])
    out = open(out, 'w')
    def req(msgs, n, seed, temp):
        b = json.dumps(dict(model='qwen4-35b-a3b', messages=msgs, max_tokens=n, stream=True, temperature=temp, top_p=.95, top_k=20, seed=seed, stream_options=dict(include_usage=True)))
        c = http.client.HTTPConnection('127.0.0.1', port, timeout=300); t0 = time.monotonic()
        c.request('POST', '/v1/chat/completions', b, {'Content-Type': 'application/json', 'x-astral-priority': 'interactive'}); r = c.getresponse(); assert r.status == 200, (r.status, r.read(300))
        first, use, text = None, None, []
        for l in iter(r.readline, b''):
            if not l.startswith(b'data: {'): continue
            d = json.loads(l[6:]); use = d.get('usage') or use
            for x in d.get('choices', []):
                for k in ('reasoning_content', 'reasoning', 'content'):
                    v = (x.get('delta') or {}).get(k)
                    if v: first = first or time.monotonic(); text.append(v)
        return dict(ttft=round((first - t0) * 1e3, 1), s=round(time.monotonic() - t0, 4), prompt=use['prompt_tokens'], out=use['completion_tokens'], cached=(use.get('prompt_tokens_details') or {}).get('cached_tokens')), ''.join(text)
    req([dict(role='user', content='Say hello.')], 32, 1, 0)
    for t in range(reps):
        for toks in SIZES:
            rng = random.Random(1000 * t + toks); n = int(toks * 3.7); a = rng.randrange(len(src) - n)
            m = [dict(role='user', content=f'Part {rng.random()}. Name the three riskiest functions below and say why.\n' + src[a:a + n])]
            r, x = req(m, 64, t + 1, 0 if t % 2 else .6); out.write(json.dumps(dict(trial=t, size=toks, kind='cold', sha=hashlib.sha256(x.encode()).hexdigest()[:16], **r)) + '\n')
            m += [dict(role='assistant', content=x or '.'), dict(role='user', content='Now answer in one short sentence: ' + src[a + 50:a + 1050])]
            r, x = req(m, 160, t + 9, .6); out.write(json.dumps(dict(trial=t, size=toks, kind='turn', sha=hashlib.sha256(x.encode()).hexdigest()[:16], **r)) + '\n'); out.flush()
def cmp(d, base, arms):
    F = {}
    for f in sorted(glob.glob(d + '/*.jsonl')):
        n = f.split('/')[-1].split('.')
        if len(n) == 3: F.setdefault(n[1], []).append([json.loads(l) for l in open(f)])
    key = lambda r: (r['trial'], r['size'], r['kind']); ref = {key(r): r for r in F[base][0]}
    def med(v): v = sorted(v); k = len(v); return (v[(k - 1) // 2] + v[k // 2]) / 2
    print('prompt tokens', {s: ref[(0, s, 'cold')]['prompt'] for s in SIZES}, 'cached', sorted({(r['kind'], r['size'], r['cached']) for r in ref.values() if r['kind'] == 'cold'}))
    for a in [base] + arms:
        for i, run in enumerate(F[a]):
            bad = [key(r) for r in run if any(r[k] != ref[key(r)][k] for k in ('sha', 'prompt', 'out', 'cached'))]; print(a, i, 'rows', len(run), 'differ', len(bad), bad[:4])
    for kind, m in (('cold', 'ttft'), ('turn', 'ttft'), ('turn', 's')):
        for a in [base] + arms:
            o = []
            for s in SIZES:
                t = lambda run: {r['trial']: r[m] for r in run if r['size'] == s and r['kind'] == kind}
                B = [t(r) for r in F[base]]; A = [t(r) for r in F[a]]
                if a == base: o.append('%d: %.1f ms self %.4f' % (s, med([v for b in B for v in b.values()]) * (1e3 if m == 's' else 1), med([B[-1][k] / B[0][k] for k in B[0]])))
                else: o.append('%d: %.4f (%s)' % (s, med([med([x[k] for x in A]) / med([x[k] for x in B]) for k in B[0]]), ' '.join('%.4f' % med([x[k] / y[k] for k in x]) for x, y in zip(A, B))))
            print(kind, m, a, ' | '.join(o))
if sys.argv[1] == 'run': run(int(sys.argv[2]), int(sys.argv[3]), sys.argv[4])
else: cmp(sys.argv[2], sys.argv[3], sys.argv[4:])

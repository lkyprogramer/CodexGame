#!/usr/bin/env python3
"""Runs rules.txt: tl.py speed | dev | test <draft> | sum. One server at a time on port 18355; outputs in out/."""
import glob, hashlib, http.client, importlib.util, json, os, random, signal, statistics as st, subprocess, sys, time
from pathlib import Path
H = Path(__file__).resolve().parent; L = Path.home() / 'inkling-lab-v3'; BIN = L / 'runs/q4/bin/astral-q4-743e4b2b'; PORT = 18355; O = H / 'out'; O.mkdir(exist_ok=True)
STOCK = L / 'models/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf'; M = {'stock': STOCK, 'edit': H / 'models/edit.gguf', 'control': H / 'models/control.gguf'}
CK = L / 'models/inkling-native'; D = {'plain': ['--no-draft'], 'dspark': [], 'dflash2': ['--draft', str(L / 'models/dflash2')]}
def mod(n, p):
    s = importlib.util.spec_from_file_location(n, p); m = importlib.util.module_from_spec(s); sys.modules[n] = m; s.loader.exec_module(m); return m
E = mod('evalset', L / 'runs/q4/r29/evalset.py'); MT = mod('score_mt_probe', L / 'runs/q4/r28/c32/eval/score_mt_probe.py')
sh = lambda *c: subprocess.run(c, capture_output=True, text=True).stdout.strip()
def idle():
    assert (L / 'runs/q4/.gpu-maintenance/owner').read_text().strip() == 'r29' and sh('systemctl', 'is-active', 'openclaw-qwen38-next.service') == 'inactive'
    for _ in range(90):
        if int(sh('nvidia-smi', '--query-gpu=memory.used', '--format=csv,noheader,nounits')) < 1024: return
        time.sleep(2)
    sys.exit('GPU busy')
def guard():
    r = subprocess.run(['bash', str(L / 'pkg/tools/driver_guard.sh'), 'check', str(L / 'evidence/driver-baseline.txt')]); assert r.returncode == 0, 'driver guard'
class Server:
    def __init__(s, name, model, draft, ctx): s.a = (name, model, draft, ctx)
    def __enter__(s):
        name, model, draft, ctx = s.a; guard(); idle(); s.log = open(O / (name + '.server.log'), 'w')
        s.p = subprocess.Popen([BIN, 'serve', M[model], '--checkpoint', CK, *D[draft], '--port', str(PORT), '--ctx', str(ctx)], env={k: v for k, v in os.environ.items() if not k.startswith('ASTRAL_')}, stdout=s.log, stderr=s.log, start_new_session=True)
        for _ in range(240):
            try:
                c = http.client.HTTPConnection('127.0.0.1', PORT, timeout=10); c.request('GET', '/ready'); r = c.getresponse(); r.read()
                if r.status == 200: s.free = int(sh('nvidia-smi', '--query-gpu=memory.free', '--format=csv,noheader,nounits')); return s
            except OSError: pass
            assert s.p.poll() is None, name + ': server died'; time.sleep(1)
        s.__exit__(); sys.exit(name + ': not ready')
    def __exit__(s, *_): os.killpg(s.p.pid, signal.SIGTERM); s.p.wait(60)
def ask(prompt, n, effort, seed, temp=1.0):
    b = dict(model='inkling-2-mini', messages=[dict(role='user', content=prompt)], max_tokens=n, temperature=temp, top_p=1.0, seed=seed, reasoning_effort=effort, stream=True, stream_options=dict(include_usage=True))
    c = http.client.HTTPConnection('127.0.0.1', PORT, timeout=1800); t0 = time.monotonic(); c.request('POST', '/v1/chat/completions', json.dumps(b), {'Content-Type': 'application/json'}); r = c.getresponse(); assert r.status == 200, (r.status, r.read(300))
    first, use, fin, x = None, {}, None, {'content': [], 'reasoning_content': []}
    for l in iter(r.readline, b''):
        if not l.startswith(b'data: {'): continue
        d = json.loads(l[6:]); use = d.get('usage') or use
        for h in d.get('choices', []):
            fin = h.get('finish_reason') or fin
            for k in x:
                v = (h.get('delta') or {}).get(k)
                if v: first = first or time.monotonic(); x[k].append(v)
    t1 = time.monotonic(); first = first or t1; a, th = ''.join(x['content']), ''.join(x['reasoning_content'])
    return dict(ttft=round(first - t0, 4), s=round(t1 - t0, 4), prompt=use.get('prompt_tokens'), out=use.get('completion_tokens'), finish=fin, sha=hashlib.sha256((th + '\0' + a).encode()).hexdigest()[:16], think=len(th)), a, th
def speed():
    src = ''.join(open(f, errors='replace').read() for f in sorted(glob.glob('/usr/lib/python3*/[a-z]*.py')) + [f for f in sorted(glob.glob('/usr/lib/python3*/[a-z]*/*.py')) if not any(x in f for x in ('/encodings/', '/test', '/idlelib/', 'pydoc_data', '-packages'))][:400])
    for d in D:
        with Server('speed_' + d, 'stock', d, 205000) as sv, open(O / f'speed_{d}.jsonl', 'w') as f:
            ask('Say hello.', 32, 'high', 1)
            for i, toks in enumerate((1000, 8000, 32000, 128000, 175000)):
                for t in (0, 1):
                    rng = random.Random(100 * i + t); n = int(toks * 3.6); at = rng.randrange(len(src) - n)
                    r, a, th = ask(f'Part {rng.random()}. Name the three riskiest functions below and say why.\n' + src[at:at + n], 256, 'high', t + 1, float(t)); f.write(json.dumps(dict(size=toks, trial=t, free=sv.free, **r)) + '\n'); f.flush()
    R = {d: [json.loads(l) for l in open(O / f'speed_{d}.jsonl')] for d in D}
    for d in D:
        print(d, 'free', R[d][0]['free'], 'same as plain', [a['sha'] == b['sha'] for a, b in zip(R['plain'], R[d])])
        for r in R[d]: print('   %6d T=%d prompt %6d ttft %7.2f s  decode %6.1f tok/s' % (r['size'], r['trial'], r['prompt'], r['ttft'], (r['out'] - 1) / max(1e-6, r['s'] - r['ttft'])))
def items(split):
    mt = [json.loads(l) for l in open(L / f'runs/q4/r28/c32/eval/mt_{"dev" if split == "dev" else "pilot"}.jsonl')]
    q = [dict(id=r['case_id'], world=r['world_id'], kind=r['domain'], prompt=r['prompt_chat'], mt=r) for r in mt]
    for s in (range(890, 895) if split == 'dev' else range(900, 910)):
        for k, g, d in (('F1.perm', E.gen_f1_perm, 32), ('F1.reg', E.gen_f1_reg, 32), ('F2', E.gen_f2, 8), ('F3', E.gen_f3, 6)):
            it = g(s, d); q.append(dict(id=it['id'], world=it['id'], kind=k, prompt=it['prompt'], ev=it))
    return q
def grade(q, a, fin):
    if fin != 'stop': return False
    return MT.score_single(q['mt'], a)['outcome'] == 'PASS' if 'mt' in q else E.grade(q['ev'], a) == 'pass'
def arms(split, models, draft):
    q = items(split)
    for m in models:
        with Server(f'{split}_{m}', m, draft, 40960):
            ask('Say hello.', 32, 'high', 1)
            for e in ('high', 'xhigh'):
                with open(O / f'{split}_{m}_{e}.jsonl', 'w') as f:
                    for x in q:
                        r, a, th = ask(x['prompt'], 16384, e, int(hashlib.sha256(x['id'].encode()).hexdigest()[:8], 16) % 1000000007)
                        f.write(json.dumps(dict(id=x['id'], world=x['world'], kind=x['kind'], ok=grade(x, a, r['finish']), **r)) + '\n'); f.flush()
                print(split, m, e, brief(load(split, m, e)), flush=True)
    guard()
def pick():
    "rule A2: the fastest draft at T = 1 up to 32K, among those with the plain run's tokens on every request"
    R = {d: [json.loads(l) for l in open(O / f'speed_{d}.jsonl')] for d in D}; same = [d for d in D if [r['sha'] for r in R[d]] == [r['sha'] for r in R['plain']]]
    return min(same, key=lambda d: sum((r['s'] - r['ttft']) / (r['out'] - 1) for r in R[d] if r['trial'] == 1 and r['size'] <= 32000))
load = lambda s, m, e: [json.loads(l) for l in open(O / f'{s}_{m}_{e}.jsonl')]
def brief(R): n = sum(r['ok'] for r in R); return dict(n=len(R), passed=n, tokens=sum(r['out'] for r in R), sec=round(sum(r['s'] for r in R), 1), sec_per_pass=round(sum(r['s'] for r in R) / max(1, n), 2), cut=sum(r['finish'] != 'stop' for r in R), empty=sum(r['finish'] == 'stop' and r['out'] < 8 for r in R))
def summary():
    best = min((-(b := brief(load('dev', 'stock', e)))['passed'], b['tokens'], e) for e in ('high', 'xhigh'))[2]; base = load('test', 'stock', best); print('S* =', best, brief(base))
    W = sorted({r['world'] for r in base}); by = lambda R: {w: [r for r in R if r['world'] == w] for w in W}; B = by(base); rnd = random.Random(29)
    def fig(X, ws):
        t = lambda Y, k: sum(r[k] for w in ws for r in Y[w]); n = lambda Y: sum(len(Y[w]) for w in ws)
        return t(X, 'out') / t(B, 'out'), (t(X, 's') / max(1, t(X, 'ok'))) / (t(B, 's') / max(1, t(B, 'ok'))), 100 * (t(X, 'ok') / n(X) - t(B, 'ok') / n(B))
    draws = [[rnd.choice(W) for _ in W] for _ in range(10000)]
    for m in M:
        for e in ('high', 'xhigh'):
            R = load('test', m, e); X = by(R); f = fig(X, W); s = [sorted(v) for v in zip(*(fig(X, d) for d in draws))]; b = brief(R)
            meets = f[0] <= .9 and f[1] <= .9 and f[2] >= -3 and b['cut'] <= brief(base)['cut']
            print(m, e, b, '| tokens %.3f [%.3f, %.3f] | s per pass %.3f [%.3f, %.3f] | passes %+.1f points [%+.1f, %+.1f]' % tuple(v for i in range(3) for v in (f[i], s[i][250], s[i][9749])), 'MEETS' if meets else 'no')
            print('    ', {k: '%d/%d %d' % (sum(r['ok'] for r in R if r['kind'] == k), sum(r['kind'] == k for r in R), sum(r['out'] for r in R if r['kind'] == k)) for k in sorted({r['kind'] for r in R})})
if __name__ == '__main__':
    c = sys.argv[1]
    if c == 'speed': speed()
    elif c == 'pick': print(pick())
    elif c == 'dev': arms('dev', ['stock'], sys.argv[2])
    elif c == 'test': arms('test', list(M), sys.argv[2])
    elif c == 'sum': summary()
    elif c == 'check':
        for s in ('dev', 'test'):
            q = items(s); print(s, len(q), len({x['id'] for x in q}))
            for x in q:
                ref = x['mt']['reference_output'] if 'mt' in x else 'ANSWER: ' + E.format_answer(x['ev']['answer'], x['ev']['meta']['atype'])
                assert grade(x, ref, 'stop') and not grade(x, '', 'stop') and not grade(x, ref, 'length'), x['id']
        print('check ok')

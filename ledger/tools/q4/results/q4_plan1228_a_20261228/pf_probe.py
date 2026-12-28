#!/usr/bin/env python3
"""r28 item 11: an interactive stream decodes while a cold interactive prompt arrives. Prints one JSON line per trial: the stream's largest gap after the
arrival, its finish, the newcomer's first token and finish. usage: pf_probe.py <port> <trials per size> <out.jsonl>"""
import glob, http.client, json, random, sys, threading, time
port, trials, out = int(sys.argv[1]), int(sys.argv[2]), open(sys.argv[3], 'w')
src = ''.join(open(f, errors='replace').read() for f in sorted(glob.glob('/usr/lib/python3*/[a-z]*.py'))[:120])
def req(text, n, seed, ev=None):
    b = json.dumps(dict(model='qwen4-35b-a3b', messages=[dict(role='user', content=text)], max_tokens=n, stream=True, temperature=.6, top_p=.95, top_k=20, seed=seed, stream_options=dict(include_usage=True)))
    c = http.client.HTTPConnection('127.0.0.1', port, timeout=120); t0 = time.monotonic()
    c.request('POST', '/v1/chat/completions', b, {'Content-Type': 'application/json', 'x-astral-priority': 'interactive'}); r = c.getresponse(); assert r.status == 200, (r.status, r.read(300))
    st, use = [], None
    while True:
        l = r.readline()
        if not l: break
        if l.startswith(b'data: {'):
            d = json.loads(l[6:]); use = d.get('usage') or use
            if any((x.get('delta') or {}).get(k) for x in d.get('choices', []) for k in ('content', 'reasoning_content', 'reasoning', 'tool_calls')):
                st.append(time.monotonic())
                if ev and len(st) == 60: ev.set()
    if ev: ev.set()
    return dict(t0=t0, st=st, end=time.monotonic(), usage=use)
def cut(rng, chars):
    a = rng.randrange(len(src) - chars); return src[a:a + chars]
req('Say hello.', 32, 1)
for t in range(trials):
    for toks in (0, 4000, 8000, 16000, 32000):
        rng = random.Random(1000 * t + toks); ev = threading.Event(); R = {}
        a = threading.Thread(target=lambda: R.__setitem__('a', req('Explain this code in detail, function by function:\n' + cut(rng, 3000), 900, t + 1, ev))); a.start(); ev.wait(60)
        t1 = time.monotonic()
        if toks: R['b'] = req('Review this code and list its risks:\n' + cut(rng, int(toks * 3.6)), 120, t + 7)
        a.join(); s = R['a']['st']; g = sorted(((y - x) * 1e3 for x, y in zip(s, s[1:]) if y >= t1), reverse=True)
        o = dict(trial=t, toks=toks, a_gap=round(g[0], 1) if g else None, a_gap3=[round(x, 1) for x in g[:3]], a_s=round(R['a']['end'] - R['a']['t0'], 3), a_out=(R['a']['usage'] or {}).get('completion_tokens'))
        if toks: b = R['b']; o.update(b_prompt=b['usage']['prompt_tokens'], b_cached=(b['usage'].get('prompt_tokens_details') or {}).get('cached_tokens'), b_ttft=round((b['st'][0] - b['t0']) * 1e3, 1), b_s=round(b['end'] - b['t0'], 3), b_out=b['usage']['completion_tokens'])
        out.write(json.dumps(o) + '\n'); out.flush()

#!/usr/bin/env python3
"""T50 over HTTP: same seed with / without the draft -> same text; another seed -> other text;
no temperature and temperature 0 -> greedy; bad values -> 400. usage: t50_http.py URL"""
import json, sys, urllib.error, urllib.request
def ask(**kw):
    b = dict(prompt="Write a short story about a lighthouse.", max_tokens=96, ignore_eos=True, **kw)
    r = urllib.request.Request(sys.argv[1] + "/v1/completions", json.dumps(b).encode(), {"Content-Type": "application/json"})
    try:
        return json.load(urllib.request.urlopen(r, timeout=120))["choices"][0]["text"]
    except urllib.error.HTTPError as e:
        return e.code
S = dict(temperature=0.8, top_p=0.95)
a, b, c = ask(seed=1, **S), ask(seed=1, speculative=False, **S), ask(seed=2, **S)
g, z = ask(), ask(temperature=0, seed=9)
r1, r2 = ask(**S), ask(**S)
ok = {"draft == plain": a == b, "seed differs": a != c, "greedy == T 0": g == z, "sampled != greedy": a != g, "no seed: fresh": r1 != r2,
      "greedy after sampling": ask() == g, "400": [ask(temperature=3), ask(top_p=2), ask(temperature="x"), ask(seed=1.5)] == [400] * 4}
print(ok); sys.exit(0 if all(ok.values()) else 1)

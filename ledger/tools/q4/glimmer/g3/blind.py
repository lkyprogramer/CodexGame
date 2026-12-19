"""v3.0.483 G3: pairs of passing diffs without model names. usage: blind.py <g3 dir> <out dir>   the key is written beside, not inside, <out dir>"""
import json, os, random, shutil, sys
G, O = sys.argv[1:]; idx = json.load(open(G + "/index.json")); g = {}
for l in open(G + "/run/grades.jsonl"): r = json.loads(l); g[(r["arm"], r["task"], r["think"], r["rep"])] = r["ok"]
pick = ["s03-rate-limit", "s04-order-notify", "s05-oversell", "s06-duplicate-callback", "s07-pay-close-race", "s10-refactor-policy", "s12-data-migration", "s13-settlement-query", "t01-rg-columns", "t02-marker-cache", "t05-query-deadline", "t06-read-plan-fallback"]
rnd = random.Random(); key = {}; shutil.rmtree(O, ignore_errors=True)
for t in pick:
    rep = next((r for r in (1, 2, 3) if g[("qwen", t, "high", r)] and g[("glimmer", t, "high", r)]), None); arms = ["qwen", "glimmer"]; rnd.shuffle(arms); os.makedirs(O + "/" + t); shutil.copy(idx[t] + "/prompt.md", O + "/" + t)
    for n, a in zip("AB", arms): shutil.copy("%s/run/%s/%s.high.r%d/diff.patch" % (G, a, t, rep), "%s/%s/%s.patch" % (O, t, n))
    key[t] = {"A": arms[0], "B": arms[1], "rep": rep}
json.dump(key, open(O + ".key.json", "w"), indent=1)

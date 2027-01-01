
import json, math, sys
X = "~/tmp/kgl2"; SZ = json.load(open(X + "/sizes.json")); E = json.load(open(X + "/effects.json")); G = 2**30; EG = 0.075804
c0 = (E["u"]["c0"] + E["g"]["c0"]) / 2
def eff(shrink):
    o = {"v": [0.0] * 40}
    for k in "ug":
        e = E[k]["e"]; m = sum(e) / 40; var = sum((x - m) ** 2 for x in e) / 40; f = max(0, 1 - E[k]["noise"] ** 2 / var) if shrink else 1; o[k] = [m + f * (x - m) for x in e]
    return o
def name(w):
    def rl(L): return "+".join(map(str, L)) if len(L) > 1 else "%d-%d" % (L[0], L[0])
    return ",".join("%s:%s" % (k, rl([l for l in range(40) if w[l] == k])) for k in "guv" if k in w)
RAW, SHR = eff(0), eff(1); pred = lambda w, T: math.exp(c0 + sum(T[w[l]][l] for l in range(40))); gib = lambda w: sum(SZ[w[l]][l] for l in range(40)) / G
def best(budget, T):
    U = 1 << 21; cap = int(budget * G) // U; INF = 9e9; dp = [0.0] + [INF] * cap; tr = []
    for l in range(40):
        nd = [INF] * (cap + 1); c = [None] * (cap + 1)
        for k in "guv":
            z = -(-SZ[k][l] // U); e = T[k][l]
            for b in range(z, cap + 1):
                x = dp[b - z] + e
                if x < nd[b]: nd[b] = x; c[b] = k
        dp = nd; tr.append(c)
    b = min(range(cap + 1), key=lambda i: dp[i]); w = []
    for l in reversed(range(40)): k = tr[l][b]; w.append(k); b -= -(-SZ[k][l] // U)
    return "".join(reversed(w))
fix = {"all g": "g" * 40, "all u": "u" * 40, "all v": "v" * 40, "Z10": "u" * 30 + "g" * 5 + "u" * 5}
for n, w in fix.items(): print("%-6s %.3f GiB predicted KL/EG %.3f (effects shrunk %.3f)" % (n, gib(w), pred(w, RAW) / EG, pred(w, SHR) / EG))
for T, t in ((RAW, "raw"), (SHR, "shrunk")):
    for b in (11.6, 12.2, 12.7, 13.2, 13.7):
        try: w = best(b, T)
        except Exception as x: print(t, b, "none", repr(x)[:60]); continue
        print("%s %.1f  %.3f GiB  KL/EG raw %.3f shrunk %.3f  g%d u%d v%d  %s" % (t, b, gib(w), pred(w, RAW) / EG, pred(w, SHR) / EG, w.count("g"), w.count("u"), w.count("v"), name(w)))

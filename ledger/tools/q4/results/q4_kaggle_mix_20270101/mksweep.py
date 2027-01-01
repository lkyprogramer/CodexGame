
import json
X = "~/tmp/kgl2"; s = open(X + "/s1/run.py").read()
def rep(s, a, b, n=1): assert s.count(a) == n, (a[:70], s.count(a)); return s.replace(a, b)
U3 = '(U, "UD-IQ3_S/Qwen4-35B-A3B-UD-IQ3_S-00001-of-00002.gguf", "u.gguf", UR), '
NG = '(U, "UD-IQ3_S/Qwen4-35B-A3B-UD-IQ3_S-00002-of-00002.gguf", "ngram.bin", UR), '
V = '(U, "UD-IQ2_M/Qwen4-35B-A3B-UD-IQ2_M-00001-of-00002.gguf", "v.gguf", UR), '
WW = '(U, "UD-IQ3_XXS/Qwen4-35B-A3B-UD-IQ3_XXS-00001-of-00002.gguf", "w.gguf", UR), '
k = s.index('for n, s in (("EG", "g:0-39")'); head = s[:k]
tail = r'''
def load(n): return {x["item"]: x for x in map(json.loads, open("%s/%s.jsonl" % (W, n)))}
R = {}
def ratio(a, b):
    ii = sorted(R[b]); rng = random.Random(1); f = lambda s: sum(sum(R[a][i]["kl"]) for i in s) / sum(sum(R[b][i]["kl"]) for i in s)
    bs = sorted(f(rng.choices(ii, k=len(ii))) for _ in range(1000)); return "%.3f [%.3f, %.3f]" % (f(ii), bs[25], bs[975])
def go(name, spec, base=None):
    if not one(name, spec): sys.exit(1)
    R[name] = load(name); its = sorted(R[name]); k = [v for i in its for v in R[name][i]["kl"]]
    say("RESULT", name, spec, "KL %.6f" % (sum(k) / len(k)), "n", len(k), ("/%s " % base + ratio(name, base)) if base else ""); print("SUMS", name, json.dumps([round(sum(R[name][i]["kl"]), 4) for i in its]), flush=True)
    return sum(k) / len(k)
eg = go("EG", "g:0-39")
@FIRST@
A, B2 = "@A@", "@B@"; q = 47; sq = {x * x % q for x in range(1, q)}; chi = lambda x: 0 if x % q == 0 else (1 if x % q in sq else -1)
HM = [[1] * 48] + [[1 if c == 0 else (-1 if r == c else chi(c - r)) for c in range(48)] for r in range(1, 48)]
assert all(sum(a * b for a, b in zip(HM[i], HM[j])) == 0 for i in range(48) for j in range(i)), "not orthogonal"
order = list(range(48)); random.Random(1).shuffle(order); longest = 0
for r in order:
    if time.time() - T0 + longest * 1.1 > 11.3 * 3600: say("time is up"); break
    t = time.time(); hi = [l for l in range(40) if HM[r][l + 1] > 0]; lo = [l for l in range(40) if l not in hi]
    go("H%02d" % r, ",".join("%s:%s" % (s, "+".join(map(str, L)) if len(L) > 1 else "%d-%d" % (L[0], L[0])) for s, L in ((A, hi), (B2, lo)) if L), "EG"); longest = max(longest, time.time() - t)
    os.remove("%s/H%02d.log" % (W, r))
say("DONE")
'''
FA = '''ev = go("EV", "v:0-39", "EG"); eu = go("EU", "u:0-39", "EG"); ez = go("EZ", "u:0-39,g:30-34", "EG")
ok = 0.50 <= eu / eg <= 0.67 and eu <= ez < eg; say("GATE", "met" if ok else "NOT MET")
if not ok: say("DONE"); sys.exit(0)'''
FB = 'go("EV", "v:0-39", "EG"); go("EW", "w:0-39", "EG"); os.remove(M + "/w.gguf")'
import re
m = json.load(open(X + "/s1/kernel-metadata.json"))
import os
for name, dl, first, a, b in (("a", U3 + NG + V, FA, "u", "v"), ("b", WW + NG + V, FB, "g", "v")):
    h = rep(head, U3 + NG, dl); t = tail.replace("@FIRST@", first).replace("@A@", a).replace("@B@", b); src = h + t; compile(src, name, "exec")
    d = X + "/sw" + name; os.makedirs(d, exist_ok=True); open(d + "/run.py", "w").write(src)
    m["id"] = "ACCOUNT/gguf-sweep-" + name; m["title"] = "gguf sweep " + name; m["kernel_sources"] = ["ACCOUNT/gguf-kl-self"]; json.dump(m, open(d + "/kernel-metadata.json", "w"), indent=1)
q = 47; sq = {x * x % q for x in range(1, q)}; chi = lambda x: 0 if x % q == 0 else (1 if x % q in sq else -1)
H = [[1] * 48] + [[1 if c == 0 else (-1 if r == c else chi(c - r)) for c in range(48)] for r in range(1, 48)]
print("orthogonal", all(sum(a * b for a, b in zip(H[i], H[j])) == 0 for i in range(48) for j in range(i)))

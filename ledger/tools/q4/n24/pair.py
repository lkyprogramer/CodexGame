import json, math, sys, itertools
D = "runs/q4/n24/"
def rd(p):
    try:
        return {x["id"]: x for x in map(json.loads, open(D + p + ".jsonl"))}
    except FileNotFoundError:
        return None
tl = tw = 0
for s in ("evg", "ev1", "ev2", "ev3"):
    c, a = rd("e1/C_" + s), rd("e1/A_" + s)
    if not c or not a: continue
    ids = c.keys() & a.keys()
    l = sum(a[i]["grade"] == "pass" and c[i]["grade"] != "pass" for i in ids); w = sum(a[i]["grade"] != "pass" and c[i]["grade"] == "pass" for i in ids)
    print(s, "C", sum(x["grade"] == "pass" for x in c.values()), "A", sum(x["grade"] == "pass" for x in a.values()), "lost", l, "won", w, "same answer text", sum(c[i]["content_sha"] == a[i]["content_sha"] for i in ids), "same length", sum(c[i]["completion_tokens"] == a[i]["completion_tokens"] for i in ids))
    if s != "evg": tl += l; tw += w
m = tl + tw
if m: print("samples together: lost", tl, "won", tw, "sign test p %.3f" % min(1, 2 * sum(math.comb(m, j) for j in range(min(tl, tw) + 1)) / 2 ** m))
r = [rd("e1/C_ev%d" % k) for k in (1, 2, 3)]; r = [x for x in r if x]
for a, b in itertools.combinations(range(len(r)), 2): print("C ev%d / ev%d flips" % (a + 1, b + 1), sum((r[a][i]["grade"] == "pass") != (r[b][i]["grade"] == "pass") for i in r[a]))

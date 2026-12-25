#!/usr/bin/env python3
"""Tables and verdict of final_panel.sh (rules in its header). usage: final_verdict.py <run dir>"""
import json, math, os, random, statistics as st, sys

q = sys.argv[1]
LENS = (8192, 32768, 131072, 204800)


def one(name):
    try:
        return json.load(open(os.path.join(q, name + ".json")))
    except (OSError, ValueError):
        return None


def lines(name):
    try:
        return [json.loads(l) for l in open(os.path.join(q, name)) if l.strip()]
    except OSError:
        return []


print("P  prefill ms | plain ms/step | speculative ms/token | accepted per round (rounds 1, 2)")
P = {}
for a in "OF":
    for n in LENS:
        rows = []
        for r in (1, 2):
            o = one("%s_%d_r%d" % (a, n, r))
            if o:
                p, s = o["plain"], o["spec"]
                rows.append((s["prefill_ms"], p["decode_ms"] / p["steps"], s["decode_ms"] / max(s["produced"], 1),
                             sum(x["accepted"] for x in s["rounds"]) / len(s["rounds"])))
        P[a, n] = [st.mean(c) for c in zip(*rows)] if rows else None
        print("%s %7d  %s" % (a, n, " | ".join("%s" % ", ".join("%.4g" % x for x in c) for c in zip(*rows)) or "MISSING"))
print("\nF against O (means): prefill, plain, speculative per token")
for n in LENS:
    if P["F", n] and P["O", n]:
        print("%7d  %+.1f%%  %+.1f%%  %+.1f%%" % ((n,) + tuple(100 * (P["F", n][i] / P["O", n][i] - 1) for i in range(3))))
print("\nN  NInfer: cold prefill ms (prompt tokens) | plain ms/token, 3 requests | mean | F plain | NInfer needs less time by (F/N - 1)")
for n in LENS:
    t = [(one("N_%d_r%d" % (n, r)) or {}).get("timings") for r in (1, 2, 3)]
    if all(t):
        x = [v["predicted_ms"] / v["predicted_n"] for v in t]
        f = P["F", n]
        print("%7d  %.0f (%s, cached %s) | %s | %.4f | %s" % (n, t[0]["prompt_ms"], t[0]["prompt_n"], t[0].get("cache_n"), " ".join("%.4f" % v for v in x), st.mean(x),
              "%.4f | %+.1f%%; prefill F %.0f" % (f[1], 100 * (f[1] / st.mean(x) - 1), f[0]) if f else "-"))
    else:
        print("%7d  MISSING" % n)


def compare(A, R, need, name):
    keys = sorted(set(A) | set(R), key=repr)
    ok = lambda X, k: bool(X.get(k))
    a, r = sum(ok(A, k) for k in keys), sum(ok(R, k) for k in keys)
    ro, ao = sum(ok(R, k) and not ok(A, k) for k in keys), sum(ok(A, k) and not ok(R, k) for k in keys)
    m = ro + ao
    p = sum(math.comb(m, i) for i in range(ro, m + 1)) / 2 ** m if m else 1.0
    items = {}
    for k in keys:
        items.setdefault(k[0], []).append(ok(A, k) - ok(R, k))
    g = random.Random(516)
    v = list(items.values())
    bs = sorted(100 * sum(map(sum, s)) / sum(map(len, s)) for s in (g.choices(v, k=len(v)) for _ in range(10000)))
    print("%s %s: A %d, R %d of %d; R-only %d, A-only %d, one-sided p(A worse) %.4f; difference %+.2f pp, item-clustered 95%% [%+.2f, %+.2f]"
          % (name, "SIGNAL" if a < r - need and p < 0.05 else "NO_SIGNAL", a, r, len(keys), ro, ao, p, 100 * (a - r) / len(keys), bs[249], bs[9749]))


print("\nQ")
H = {a: lines("ph_%s.jsonl" % a) for a in "AR"}
E = {a: [x for r in (1, 2) for x in lines("ev_%s%d.jsonl" % (a, r))] for a in "AR"}
bad = {a: sum((x["why"] or "").startswith("error") for x in H[a]) + sum(x["grade"] == "error" for x in E[a]) for a in "AR"}
sha = {x["items_sha256"] for a in H for x in H[a]}
full = all(len(H[a]) == 270 and len(E[a]) == 416 for a in "AR") and not any(bad.values()) and len(sha) == 1 and {x["id"] for x in E["A"]} == {x["id"] for x in E["R"]}
print("FI1", "PASS" if full else "FAIL", {a: (len(H[a]), len(E[a]), bad[a]) for a in "AR"}, sorted(s[:16] for s in sha))
think = {a: {(x["item"], x["seed"]): x["pass"] for x in H[a] if x["track"] == "think"} for a in "AR"}
compare(think["A"], think["R"], 12, "FI2 think")
ev = {a: {(x["id"], x["rep"]): x["grade"] == "pass" for x in E[a]} for a in "AR"}
compare(ev["A"], ev["R"], 17, "FI3 evalset")
for tr in ("greedy", "think"):
    for s in ("hmath-14", "hcode-10", "instr-6"):
        c = {a: [x["pass"] for x in H[a] if x["track"] == tr and x["suite"] == s] for a in "AR"}
        print("  %s %s: A %d, R %d of %d" % (tr, s, sum(c["A"]), sum(c["R"]), len(c["R"])))
for t in sorted({x["family"] for x in E["A"]}):
    c = {a: [x["grade"] == "pass" for x in E[a] if x["family"] == t] for a in "AR"}
    print("  evalset %s: A %d, R %d of %d" % (t, sum(c["A"]), sum(c["R"]), len(c["R"])))
for a in "AR":
    print("  %s: truncated %d, panel tokens %d in %.0f s; evalset tokens %d" % (a, sum(x["finish"] == "length" for x in H[a]),
          sum((x["usage"] or {}).get("completion_tokens", 0) for x in H[a]), sum(x["total_ms"] or 0 for x in H[a]) / 1000, sum(x["completion_tokens"] or 0 for x in E[a])))

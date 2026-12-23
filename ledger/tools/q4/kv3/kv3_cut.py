#!/usr/bin/env python3
"""KV-3 / draft cut: what a rule for how many drafts to verify would give, from the rounds of a run that verified all seven
(ASTRAL_Q4_DRAFT_FLOOR=0.0, chances in the round log). A round cut at k drafts yields 1 + min(accepted, k) tokens and costs the proposal
and a verify of k + 1 rows. usage: kv3_cut.py <requests.jsonl> [<requests.jsonl> with cut rounds, for the verify times]"""
import bisect, collections, json, sys


def rounds(p):
    for l in open(p):
        r = json.loads(l)
        r = r.get("data", r)
        for x in r.get("round_log") or []:
            if not x[6]:
                yield r, x


R = [(r["request_id"] if "request_id" in r else id(r), x[2], [c / 1000 for c in x[-1]], x[4]) for r, x in rounds(sys.argv[1]) if isinstance(x[-1], list) and len(x[1]) == 7]
V = collections.defaultdict(list)
for p in sys.argv[1:]:
    for _, x in rounds(p):
        V[len(x[1]) + 1].append(x[5])
V = {k: sorted(v)[len(v) // 2] / 1e3 for k, v in V.items()}
D = sorted(x[3] for x in R)[len(R) // 2] / 1e3
print("rounds %d, proposal %.3f ms, verify ms by rows %s" % (len(R), D, {k: round(v, 3) for k, v in sorted(V.items())}))
print("depth: mean chance against accepted share")
for d in range(7):
    print("  %d: %.3f %.3f" % (d + 1, sum(c[d] for _, _, c, _ in R) / len(R), sum(a > d for _, a, _, _ in R) / len(R)))
# Calibration, fitted on one half of the rounds, judged on the other: accepted share by chance, per depth, monotone.
def fit(rs):
    T = []
    for d in range(7):
        s = sorted((c[d], a > d) for _, a, c, _ in rs)
        n = max(1, len(s) // 25)
        b = [[sum(x[0] for x in s[i:i + n]) / len(s[i:i + n]), sum(x[1] for x in s[i:i + n]), len(s[i:i + n])] for i in range(0, len(s), n)]
        out = []
        for x in b:
            out.append(x[:])
            while len(out) > 1 and out[-2][1] / out[-2][2] > out[-1][1] / out[-1][2]:
                q = out.pop()
                w = out[-1][2] + q[2]
                out[-1] = [(out[-1][0] * out[-1][2] + q[0] * q[2]) / w, out[-1][1] + q[1], w]
        T.append(([o[0] for o in out], [o[1] / o[2] for o in out]))
    return T
def cal(T, c):
    o = []
    for d, p in enumerate(c):
        x, y = T[d]
        i = bisect.bisect(x, p)
        o.append(y[0] if i == 0 else y[-1] if i == len(x) else y[i - 1] + (y[i] - y[i - 1]) * (p - x[i - 1]) / (x[i] - x[i - 1] + 1e-12))
    return o
def floor(f):
    def k(c):
        n = 0
        while n < 7 and c[n] >= f:
            n += 1
        return n
    return k
def cost(l, m=lambda c: c):
    def k(c):
        c = m(c)
        best, at, s = 0.0, 0, 0.0
        for n in range(1, 8):
            s += c[n - 1]
            g = s - l * (V[n + 1] - V[1])
            if g > best:
                best, at = g, n
        return at
    return k
def rate(rs, k):
    t = m = 0
    for _, a, c, _ in rs:
        n = k(c)
        t += 1 + min(a, n)
        m += D + V[n + 1]
    return m / t, t / len(rs)
half = [R[::2], R[1::2]]
base = rate(R, floor(0.35))[0]
def show(name, v):
    print("%-26s ms/token %.4f (%.4f of floor 0.35), tokens/round %.2f" % (name, v[0], v[0] / base, v[1]))
for f in (0, 0.1, 0.15, 0.2, 0.25, 0.3, 0.35, 0.4, 0.5):
    show("floor %.2f" % f, rate(R, floor(f)))
for l in (0.2, 0.25, 0.3, 0.35, 0.4, 0.45, 0.5):
    show("cost %.2f" % l, rate(R, cost(l)))
T = [fit(half[1]), fit(half[0])]
for l in (0.3, 0.35, 0.4, 0.45):
    a, b = (rate(half[i], cost(l, lambda c, i=i: cal(T[i], c))) for i in (0, 1))
    show("cost %.2f calibrated" % l, ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2))
show("oracle", rate(R, lambda c: 0) if not R else (lambda q: (sum(D + V[min(a, 7) + 1] for _, a, _, _ in q) / sum(1 + a for _, a, _, _ in q), sum(1 + a for _, a, _, _ in q) / len(q)))(R))

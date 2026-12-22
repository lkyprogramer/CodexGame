#!/usr/bin/env python3
"""KV-2: what moving a state costs a round. Every round of the concurrent runs at 4 MiB a round (gate2c M4, gate2f S and M4) against the
same round of the same request alone (same prompt, reuse, tokens and drafts), per set and together; the interval resamples requests.
usage: kv2_moving.py <runs/q4/kv2 directory>"""
import hashlib, json, os, random, sys
R = sys.argv[1]
ends = lambda p: [x["data"] for x in map(json.loads, open(p)) if x.get("event") == "request_end" and x.get("data", {}).get("round_log")]
key = lambda d: (d["prompt_tokens"], d["reused_tokens"], hashlib.sha256(json.dumps(d["tokens"]).encode()).hexdigest())


def paired(p, solo):
    o = []
    for q, d in enumerate(ends(p)):
        rl = d["round_log"]
        rs = [r for r in solo.get(key(d), []) if [x[:4] for x in r] == [x[:4] for x in rl]]
        for j, x in enumerate(rl if rs else []):
            v = sorted(r[j][4] + r[j][5] for r in rs)
            o.append((len(x) >= 8, x[4] + x[5], v[len(v) // 2], p + str(q)))
    return o


def line(name, o):
    m, z = [x for x in o if x[0]], [x for x in o if not x[0]]
    mean = lambda r: sum(x[1] for x in r) / sum(x[2] for x in r)
    med = lambda r: sorted(x[1] / x[2] for x in r)[len(r) // 2]
    top = sorted((x[1] - x[2] for x in m), reverse=True)[:max(1, len(m) // 50)]
    print("%-15s moving: %4d rounds, mean %.4f, median %.4f; not moving: %4d rounds, mean %.4f, median %.4f; the slowest 2%% of the moving rounds add %.4f" % (
        name, len(m), mean(m), med(m), len(z), mean(z), med(z), sum(top) / sum(x[2] for x in m)))


every = []
for g, arms in (("gate2c", ("M4",)), ("gate2f", ("S", "M4"))):
    solo = {}
    for f in ("O_ref", "O_follow"):
        for d in ends("%s/%s/%s_requests.jsonl" % (R, g, f)):
            solo.setdefault(key(d), []).append(d["round_log"])
    for a in arms:
        for x in ("par2", "par3", "par4", "big", "cut"):
            p = "%s/%s/%s_%s_requests.jsonl" % (R, g, a, x)
            if os.path.exists(p):
                o = paired(p, solo)
                line("%s %s_%s" % (g, a, x), o)
                every += o
line("all", every)
by = {}
for x in every:
    if x[0]:
        v = by.setdefault(x[3], [0, 0])
        v[0] += x[1]
        v[1] += x[2]
random.seed(1)
ks, b = list(by.values()), []
for _ in range(4000):
    s = [random.choice(ks) for _ in ks]
    b.append(sum(x[0] for x in s) / sum(x[1] for x in s))
b.sort()
print("all, moving: 95%% interval %.4f to %.4f over %d requests" % (b[100], b[3900], len(ks)))

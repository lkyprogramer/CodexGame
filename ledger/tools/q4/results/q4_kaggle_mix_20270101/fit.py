
import json, re, math, random, os, sys, struct, urllib.request
X = "~/tmp/kgl2"
sys.path.insert(0, X)
import gg
U = "unsloth/Qwen4-35B-A3B-GGUF"; UR = "e1bd2361e113c6445bcacb4f1f9c8b99e46a2dda"
SRC = dict(u=(U, "UD-IQ3_S/Qwen4-35B-A3B-UD-IQ3_S-00001-of-00002.gguf", UR), v=(U, "UD-IQ2_M/Qwen4-35B-A3B-UD-IQ2_M-00001-of-00002.gguf", UR), g=("ISTA-DASLab/Qwen4-35B-A3B-GSQ-RCO-GGUF", "Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf", "5b8788d17dd22efd7ba0b78c05ac2d02ce35a121"))
sj = X + "/sizes.json"
if not os.path.exists(sj):
    out = {}
    for k, (r, p, rev) in SRC.items():
        q = urllib.request.Request("https://huggingface.co/%s/resolve/%s/%s" % (r, rev, p), headers={"Range": "bytes=0-41943039", "User-Agent": "python"}); h = X + "/h.tmp"
        with urllib.request.urlopen(q, timeout=120) as f, open(h, "wb") as w:
            while True:
                c = f.read(1 << 20)
                if not c: break
                w.write(c)
        T = gg.read(h)["T"]; out[k] = [sum(gg.nbytes(*T["blk.%d.ffn_%s_exps.weight" % (l, j)][:2]) for j in ("gate", "up", "down")) for l in range(40)]; os.remove(h)
    json.dump(out, open(sj, "w"))
SZ = json.load(open(sj))
def load(n):
    runs, last = {}, None
    for line in open("%s/gguf-sweep-%s.log" % (X, n), errors="replace"):
        m = re.search(r'RESULT (\w+) (\S+) KL ([\d.]+) n (\d+)', line)
        if m: runs[m[1]] = [m[2], None, int(m[4])]
        m = re.search(r'SUMS (\w+) (\[[^\]]*\])', line)
        if m and m[1] in runs: runs[m[1]][1] = json.loads(m[2])
    return {k: v for k, v in runs.items() if v[1]}
def layers(spec):
    who = {}
    for s in spec.split(","):
        k, r = s.split(":")
        for l in (range(int(r.split("-")[0]), int(r.split("-")[1]) + 1) if "-" in r else map(int, r.split("+"))): who[l] = k
    return who
def design(runs, hi):
    """P with coefficients = P y for the least squares of: constant + sum of layer effects (hi instead of v)"""
    ks = [k for k in runs if k[0] == "H"]; A = [[1.0] + [1.0 if layers(runs[k][0])[l] == hi else 0.0 for l in range(40)] for k in ks]; n = 41
    M = [[sum(r[i] * r[j] for r in A) for j in range(n)] + [r[i] for r in A] for i in range(n)]
    for i in range(n):
        p = max(range(i, n), key=lambda q: abs(M[q][i])); M[i], M[p] = M[p], M[i]; d = M[i][i]; assert abs(d) > 1e-9; M[i] = [x / d for x in M[i]]
        for j in range(n):
            if j != i and M[j][i]:
                f = M[j][i]; M[j] = [x - f * y for x, y in zip(M[j], M[i])]
    return ks, A, [r[n:] for r in M]
def fit(runs, D, idx):
    ks, A, P = D; y = [math.log(sum(runs[k][1][i] for i in idx) / len(idx)) for k in ks]; c = [sum(a * b for a, b in zip(r, y)) for r in P]
    rss = sum((v - sum(a * b for a, b in zip(r, c))) ** 2 for v, r in zip(y, A)); return c[0], c[1:], (rss / max(1, len(y) - 41)) ** .5
def sd(v): m = sum(v) / len(v); return (sum((x - m) ** 2 for x in v) / len(v)) ** .5
if __name__ == "__main__":
    for k in SZ: print("size", k, "%.3f GiB" % (sum(SZ[k]) / 2**30))
    res = {}
    for n, hi in (("a", "u"), ("b", "g")):
        R = load(n); nh = sum(k[0] == "H" for k in R)
        print("sweep", n, "runs", nh, {k: round(sum(v[1]) / v[2], 6) for k, v in R.items() if k[0] == "E"})
        if nh < 42: print("  too few for 41 unknowns yet"); continue
        N = len(R["EG"][1]); nt = R["EG"][2]; off = math.log(N / nt); D = design(R, hi)
        c0, e, s = fit(R, D, range(N)); rng = random.Random(1); B = [fit(R, D, rng.choices(range(N), k=N))[1] for _ in range(200)]; se = [sd([b[l] for b in B]) for l in range(40)]
        hs = [math.log(sum(v[1]) / v[2]) for k, v in R.items() if k[0] == "H"]
        print("  residual sd %.4f (%d df), log KL of the runs sd %.4f, noise of one effect %.4f, sd of the effects %.4f" % (s, nh - 41, sd(hs), s / (nh / 4) ** .5, sd(e)))
        print("  predicted all-v %.6f, all-%s %.6f, ratio %.3f" % (math.exp(c0 + off), hi, math.exp(c0 + off + sum(e)), math.exp(sum(e))))
        print("  effects %", " ".join("%d:%+.1f(%.1f)" % (l, 100 * e[l], 100 * se[l]) for l in range(40)))
        res[hi] = dict(e=e, se=se, s=s, c0=c0 + off, noise=s / (nh / 4) ** .5)
    json.dump(res, open(X + "/effects.json", "w"))

"""v3.0.455: P0 width policy by match length L (how far the match extends before the last n tokens), walk simulation as in
pa_analyze.py (cap 7; a lookup round costs 50 us + the measured verify+commit median of its width in its context bucket). Policies:
full (7 tokens), Lmin<x> (7 tokens when L >= x, else DFlash2), ramp<d> (min(7, L // d) tokens, DFlash2 when that is 0).
Also: acceptance of full proposals by L bucket.
usage: python3 -IB pa_lookup_sweep2.py <run dir> [...]"""
import collections, json, statistics, sys

CAP, LOOKUP_US, LMAX = 7, 50.0, 4096
POL = [("full", lambda L: 7)] + [("Lmin%d" % x, (lambda x: lambda L: 7 if L >= x else 0)(x)) for x in (12, 16, 24, 32, 64)] + \
      [("ramp%d" % d, (lambda d: lambda L: min(7, L // d))(d)) for d in (2, 3, 4, 6)]

def bucket(ctx):
    return "<16K" if ctx < 16384 else "16-64K" if ctx < 65536 else "64-128K" if ctx < 131072 else ">=128K"

def lb(L):
    return "8-11" if L < 12 else "12-15" if L < 16 else "16-31" if L < 32 else "32-63" if L < 64 else "64-255" if L < 256 else ">=256"

def load(o):
    tasks, reqs = [], []
    for l in open(o + "/tasks.txt"):
        f = l.split()
        if f and not l.startswith("check"):
            a = dict(x.split("=", 1) for x in f[1:] if "=" in x)
            tasks.append((f[0] if a["rc"] == "0" else "stopped", int(a["requests"])))
    for l in open(o + "/requests.jsonl"):
        x = json.loads(l)
        if x["event"] == "request_end":
            reqs.append(x["data"])
    lab = []
    for n, k in tasks:
        lab += [n.split(".")[0]] * k
    return list(zip(lab, reqs))

def walk(d, g, pol, vcost, accL):
    prompt, out, rl = d["prompt"], d["tokens"], d["round_log"]
    seq = prompt + out
    P, n_out = len(prompt), len(out)
    anchors = [r[0] - P for r in rl]
    base = sum(r[4] + r[5] for r in rl)
    idx, built = {}, 0
    t = rl[0][4] + rl[0][5]
    k, ri, used, toks = anchors[0] + rl[0][2] + 1, 0, 0, 0
    while k < n_out:
        while ri + 1 < len(anchors) and anchors[ri + 1] <= k:
            ri += 1
        end = P + k + 1
        while built + g <= end - 1:
            idx[tuple(seq[built:built + g])] = built
            built += 1
        pos = idx.get(tuple(seq[end - g:end])) if end >= g else None
        prop = seq[pos + g:min(pos + g + CAP, end)] if pos is not None else None
        if prop:
            L = g
            while L < LMAX and pos - 1 - (L - g) >= 0 and seq[pos - 1 - (L - g)] == seq[end - 1 - L]:
                L += 1
            kk = pol(L)
            if accL is not None:
                a = 0
                while a < len(prop) and k + 1 + a < n_out and out[k + 1 + a] == prop[a]:
                    a += 1
                accL[lb(L)].append(a)
            if kk > 0:
                prop = prop[:kk]
                a = 0
                while a < len(prop) and k + 1 + a < n_out and out[k + 1 + a] == prop[a]:
                    a += 1
                t += LOOKUP_US + vcost(P + k, len(prop) + 1)
                used += 1; toks += a + 1
                k += a + 1
                continue
        r = rl[ri]
        span = r[2] + 1
        if anchors[ri] == k:
            t += r[4] + r[5]
            k += span
        else:
            stop = anchors[ri] + span
            t += max(0, stop - k) / span * (r[4] + r[5])
            k = max(stop, k + 1)
    return base, t, used, toks

for o in sys.argv[1:]:
    rs = load(o)
    vt = collections.defaultdict(list)
    for _, d in rs:
        for r in (d.get("round_log") or [])[1:]:
            if not (len(r) > 6 and r[6] == 1):
                vt[(bucket(r[0]), len(r[1]) + 1)].append(r[5])
    VT = {k: statistics.median(v) for k, v in vt.items() if len(v) >= 5}
    def vcost(ctx, w):
        b = bucket(ctx)
        if (b, w) in VT:
            return VT[(b, w)]
        near = sorted((abs(w2 - w), v) for (b2, w2), v in VT.items() if b2 == b)
        return near[0][1] if near else max(VT.values())
    acc = collections.defaultdict(lambda: [0.0, 0.0, 0, 0])
    accL = collections.defaultdict(list)
    for tier, d in rs:
        if tier == "stopped" or d["mode"] not in ("spec", "spec-sampled") or not d.get("round_log") or not d.get("prompt") or not d.get("tokens"):
            continue
        for g in (6, 8):
            for name, pol in POL:
                b, t, u, tk = walk(d, g, pol, vcost, accL if (g == 8 and name == "full") else None)
                for key in ((tier, g, name), ("all", g, name)):
                    a = acc[key]; a[0] += b; a[1] += t; a[2] += u; a[3] += tk
    print("==", o.rstrip("/").split("/")[-1])
    print("  verify+commit median by width (DFlash2 rounds, all buckets): " + "  ".join("w%d %.2f" % (w, statistics.median(sum((v for (b, w2), v in vt.items() if w2 == w), [])) / 1000) for w in range(1, 9) if any(w2 == w for (b, w2) in vt)))
    print("  G 8 full proposals by match length L: rounds, accepted mean, share accepting 0, share accepting all 7")
    for k in ("8-11", "12-15", "16-31", "32-63", "64-255", ">=256"):
        v = accL.get(k, [])
        if v:
            print("    L %-7s %5d  %.2f  %3.0f%%  %3.0f%%" % (k, len(v), sum(v) / len(v), 100.0 * sum(1 for a in v if a == 0) / len(v), 100.0 * sum(1 for a in v if a >= 7) / len(v)))
    for key in sorted(acc, key=lambda k: (k[0], k[1], k[2])):
        b, t, u, tk = acc[key]
        print("  %-8s G %d %-7s real %8.0f ms -> %8.0f ms (%+.1f%% tokens/s), lookup rounds %5d, %.2f tokens/round" % (key[0], key[1], key[2], b / 1000, t / 1000, 100.0 * b / t - 100, u, tk / u if u else 0))
    sys.stdout.flush()

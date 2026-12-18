"""v3.0.455: P0 policy sweep on the pi acceptance logs (pa_analyze.py's walk simulation, cap 7): lookup replaces the DFlash2
round only when its proposal has at least LMIN tokens. Prints, per mode (greedy spec / spec-sampled) and tier, real vs simulated
time for each G x LMIN.
usage: python3 -IB pa_lookup_sweep.py <run dir> [<run dir> ...]"""
import collections, json, statistics, sys

CAP, LOOKUP_US = 7, 50.0
GS, LMINS = (6, 8, 12), (1, 3, 5, 7)

def bucket(ctx):
    return "<16K" if ctx < 16384 else "16-64K" if ctx < 65536 else "64-128K" if ctx < 131072 else ">=128K"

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
    assert len(lab) == len(reqs)
    return list(zip(lab, reqs))

def walk(d, g, lmin, vcost):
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
        if prop and len(prop) >= lmin:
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
            vt[(bucket(r[0]), len(r[1]) + 1)].append(r[5])
    VT = {k: statistics.median(v) for k, v in vt.items() if len(v) >= 5}
    def vcost(ctx, w):
        b = bucket(ctx)
        if (b, w) in VT:
            return VT[(b, w)]
        near = sorted((abs(w2 - w), v) for (b2, w2), v in VT.items() if b2 == b)
        return near[0][1] if near else max(VT.values())
    acc = collections.defaultdict(lambda: [0.0, 0.0, 0, 0])
    for tier, d in rs:
        if tier == "stopped" or d["mode"] not in ("spec", "spec-sampled") or not d.get("round_log") or not d.get("prompt") or not d.get("tokens"):
            continue
        for g in GS:
            for lm in LMINS:
                b, t, u, tk = walk(d, g, lm, vcost)
                for key in ((d["mode"], tier, g, lm), (d["mode"], "all", g, lm)):
                    a = acc[key]; a[0] += b; a[1] += t; a[2] += u; a[3] += tk
    print("==", o.rstrip("/").split("/")[-1])
    for key in sorted(acc):
        b, t, u, tk = acc[key]
        print("  %-12s %-8s G %2d LMIN %d: real %8.0f ms -> %8.0f ms (%+.1f%% tokens/s), lookup rounds %5d, %.2f tokens/round" % (key[0], key[1], key[2], key[3], b / 1000, t / 1000, 100.0 * b / t - 100, u, tk / u if u else 0))
    sys.stdout.flush()

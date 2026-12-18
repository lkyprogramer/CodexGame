"""v3.0.464: cross-request suffix ring (as qwengine's QWENGINE_SUFFIX_CACHE: recent outputs, 65,536 tokens, windows 8 then 4)
on top of the deployed prompt lookup (ASTRAL_Q4_LOOKUP=8, cap 7), replayed on lab pi runs with round logs (lookup off, so every
round is a measured DFlash2 round). Walk and cost model as pa_lookup_sweep2.py: a lookup or ring round costs 50 us + the measured
verify+commit median of its width in its context bucket; the draft's catch-up after a lookup round is not counted (optimistic).
A round tries the prompt lookup first, then the ring (each window in turn), then DFlash2.
Ring scopes (what an earlier request may lend), each within the last 65,536 output tokens:
  session  earlier requests of the same pi session (its tasks run with -c, and their subagents)
  others   the same session, plus sessions of the other task family (no replay of the same prompts in another rep or effort)
  all      every earlier request (includes the same prompts replayed in earlier reps: a benchmark artifact, upper bound only)
Aggregates only (no token ids or text). usage: python3 -IB pa_ring.py <run dir> [...]"""
import bisect, collections, json, statistics, sys

CAP, LOOKUP_US, G, RING = 7, 50.0, 8, 65536
SCOPES = ("session", "others", "all")
WINDOWS = ((8,), (8, 4))

def bucket(ctx):
    return "<16K" if ctx < 16384 else "16-64K" if ctx < 65536 else "64-128K" if ctx < 131072 else ">=128K"

def load(o):
    tasks, walls, reqs = [], {}, []
    for l in open(o + "/tasks.txt"):
        f = l.split()
        if f and not l.startswith("check"):
            a = dict(x.split("=", 1) for x in f[1:] if "=" in x)
            tasks.append((f[0], a["rc"] == "0", int(a["requests"])))
            walls[f[0]] = float(a["wall"])
    for l in open(o + "/requests.jsonl"):
        x = json.loads(l)
        if x["event"] == "request_end":
            reqs.append(x["data"])
    lab = []
    for n, ok, k in tasks:
        lab += [(n, ok)] * k
    assert len(lab) == len(reqs), (o, len(lab), len(reqs))
    return lab, reqs, walls

class Ring:
    def __init__(self):
        self.g, self.start, self.end, self.sess, self.fam = [], [], [], [], []
        self.idx = {w: {} for w in (8, 4)}

    def add(self, out, sess, fam):
        s = len(self.g)
        self.g += out
        self.start.append(s); self.end.append(len(self.g)); self.sess.append(sess); self.fam.append(fam)
        for w, ix in self.idx.items():
            for p in range(s, len(self.g) - w + 1):
                ix.setdefault(tuple(self.g[p:p + w]), []).append(p)

    def lookup(self, key, w, scope, sess, fam):
        c = self.idx[w].get(key)
        if not c:
            return None
        lo = len(self.g) - RING
        for p in reversed(c[-256:]):
            if p < lo:
                break
            r = bisect.bisect_right(self.start, p) - 1
            if scope == "session" and self.sess[r] != sess:
                continue
            if scope == "others" and self.sess[r] != sess and self.fam[r] == fam:
                continue
            prop = self.g[p + w:min(p + w + CAP, self.end[r])]
            if prop:
                return prop
        return None

def walk(d, vcost, ring, st):
    """ring: None (prompt lookup only, as deployed) or (Ring, scope, windows, sess, fam). st: [ctx rounds, ctx tokens, ring rounds,
    ring tokens, ring rounds accepting 0]. Returns (measured DFlash2 us, simulated us)."""
    prompt, out, rl = d["prompt"], d["tokens"], d["round_log"]
    seq = prompt + out
    P, n_out = len(prompt), len(out)
    anchors = [r[0] - P for r in rl]
    base = sum(r[4] + r[5] for r in rl)
    idx, built = {}, 0
    t = rl[0][4] + rl[0][5]
    k, ri = anchors[0] + rl[0][2] + 1, 0
    while k < n_out:
        while ri + 1 < len(anchors) and anchors[ri + 1] <= k:
            ri += 1
        end = P + k + 1
        while built + G <= end - 1:
            idx[tuple(seq[built:built + G])] = built
            built += 1
        pos = idx.get(tuple(seq[end - G:end])) if end >= G else None
        prop = seq[pos + G:min(pos + G + CAP, end)] if pos is not None else None
        src = 0
        if not prop and ring is not None:
            R, scope, wins, sess, fam = ring
            for w in wins:
                if end >= w:
                    prop = R.lookup(tuple(seq[end - w:end]), w, scope, sess, fam)
                    if prop:
                        src = 2
                        break
        if prop:
            a = 0
            while a < len(prop) and k + 1 + a < n_out and out[k + 1 + a] == prop[a]:
                a += 1
            t += LOOKUP_US + vcost(P + k, len(prop) + 1)
            st[src] += 1; st[src + 1] += a + 1
            if src == 2 and a == 0:
                st[4] += 1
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
    return base, t

for o in sys.argv[1:]:
    lab, reqs, walls = load(o)
    vt = collections.defaultdict(list)
    for d in reqs:
        for r in (d.get("round_log") or [])[1:]:
            vt[(bucket(r[0]), len(r[1]) + 1)].append(r[5])
    VT = {k: statistics.median(v) for k, v in vt.items() if len(v) >= 5}
    def vcost(ctx, w):
        b = bucket(ctx)
        if (b, w) in VT:
            return VT[(b, w)]
        near = sorted((abs(w2 - w), v) for (b2, w2), v in VT.items() if b2 == b)
        return near[0][1] if near else max(VT.values())
    R = Ring()
    arms = ["ctx"] + ["%s/%s" % (s, "+".join(map(str, w))) for s in SCOPES for w in WINDOWS]
    acc = collections.defaultdict(lambda: [0.0, 0.0])
    sts = collections.defaultdict(lambda: [0, 0, 0, 0, 0])
    nreq = collections.Counter()
    tierwall = collections.Counter()
    for n, w in walls.items():
        tierwall[n.split(".")[0][0]] += w
    for (name, ok), d in zip(lab, reqs):
        grp, rep = name.split(".")[0], name.split(".")[-1]
        sess, fam = grp + "." + rep, grp[0]
        out = d.get("tokens") or []
        timed = ok and d.get("mode") in ("spec", "spec-sampled") and d.get("round_log") and d.get("prompt") and out
        if timed:
            tier = fam
            nreq[tier] += 1
            for arm in arms:
                if arm == "ctx":
                    ring = None
                else:
                    s, w = arm.split("/")
                    ring = (R, s, tuple(int(x) for x in w.split("+")), sess, fam)
                b, t = walk(d, vcost, ring, sts[(tier, arm)])
                for key in ((tier, arm), ("all", arm)):
                    acc[key][0] += b; acc[key][1] += t
        R.add(out, sess, fam)
    print("==", o.rstrip("/").split("/")[-1], " timed requests", dict(nreq), " ring tokens", len(R.g))
    for tier in sorted({k[0] for k in acc}):
        base, ctx = acc[(tier, "ctx")]
        wall = sum(tierwall.values()) if tier == "all" else tierwall[tier]
        share = base / 1e6 / wall if wall else 0
        print("  tier %-3s  decode (measured DFlash2) %.1f s of task wall %.1f s (%.0f%%); prompt lookup alone %+.1f%% tokens/s" % (tier, base / 1e6, wall, 100 * share, 100.0 * base / ctx - 100))
        for arm in arms[1:]:
            t = acc[(tier, arm)][1]
            gain = ctx / t - 1
            wall_gain = 1 / (1 - share + share * t / ctx) - 1
            if tier == "all":
                s = [sum(sts[(x, arm)][i] for x in ("a", "b")) for i in range(5)]
            else:
                s = sts[(tier, arm)]
            print("    %-14s vs prompt lookup alone: decode %+.2f%%, wall %+.2f%%; ring rounds %6d, %.2f tokens/round, %3.0f%% accept none" % (arm, 100 * gain, 100 * wall_gain, s[2], s[3] / s[2] if s[2] else 0, 100.0 * s[4] / s[2] if s[2] else 0))
    sys.stdout.flush()

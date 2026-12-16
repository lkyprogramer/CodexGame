#!/usr/bin/env python3
"""L4 LP-5 (v3.0.440): an offline upper bound for a suffix / prompt-lookup draft beside DFlash2, from qwen4-spec JSONs that keep
every round (pos, anchor, drafts, accepted) and the prompt ids. At each DFlash2 round the context is the prompt plus the output up
to and including the anchor; the lookup takes the longest n in (32, 16, 8, 4, 2) whose last n context tokens occurred before, at
their most recent earlier occurrence, and proposes the tokens that followed (at most CAP). a_S = the proposal's common prefix with
the real output after the anchor (positions past the end of the output are censored: the count stops there). Per prompt: DFlash2
tokens per round, lookup hit rounds (n >= 4), rounds where a_S > a_D, and the oracle tokens per round with max(a_D, a_S) at each
DFlash2 round (an upper bound: it keeps DFlash2's round boundaries and picks the better source with hindsight).
v3.0.452 fix: every output position before the anchor is indexed before the lookup (v3.0.440 indexed only the anchors, so
matches whose earlier occurrence ended on a token accepted between two anchors were missed); --anchor-only keeps the old
indexing for comparison. --selftest runs a CPU counter-example that the old indexing misses. Also v3.0.452: replacing a
DFlash2 round by the lookup is charged the verify width of the proposal's real length, not always the cap.
v3.0.453 --cap7: the caps 8 / 16 above (verify widths 9 / 17) exceed what the API session verifies (the draft block, 8 rows with
the anchor), so this mode takes the one feasible cap, 7, pooled over all trajectories (sum of ms / sum of tokens): root
replacement gated at n >= 4 / 8 / 16 and agree-extend, every round charged 0.05 ms for the lookup, window 45 costs as above.
usage: lp5_oracle.py [--anchor-only | --cap7] <spec.json>:<prompt.ids> ... | lp5_oracle.py --selftest"""
import json
import sys

NS = (32, 16, 8, 4, 2)
V200 = (5.36, 6.47, 7.58, 8.36, 9.27, 9.95, 10.74, 11.58)
V8 = (4.89, 5.94, 7.11, 7.95, 8.82, 9.54, 10.31, 11.07)


def load_ids(p):
    t = open(p).read().replace(",", " ").split()
    return [int(x) for x in t if x.lstrip("-").isdigit()]


CAPS = (8, 16)
ANCHOR_ONLY = False


def lookups(prompt, out, rounds, cap, anchor_only=False):
    """Per DFlash2 round: (n, proposal) for the longest n in NS whose last n context tokens (prompt + output up to and
    including the anchor) occurred earlier, taken at the most recent earlier occurrence, proposal = up to cap tokens that
    followed it; (0, []) without a match. anchor_only reproduces v3.0.440, which indexed only the anchor positions."""
    P = len(prompt)
    ctx = list(prompt)
    idx = {n: {} for n in NS}

    def add(i):  # index the n-gram ending at position i (inclusive) -> i
        for n in NS:
            if i + 1 >= n:
                idx[n][hash(tuple(ctx[i + 1 - n:i + 1]))] = i

    for i in range(len(ctx)):
        add(i)
    done = len(ctx)  # positions below this are indexed
    res = []
    for r in rounds:
        k = r["pos"] - P  # index of the anchor in out
        while len(ctx) < P + k + 1:
            ctx.append(out[len(ctx) - P])
        end = len(ctx) - 1
        if not anchor_only:
            for i in range(done, end):  # the tokens accepted since the last anchor
                add(i)
        # the newest n-grams must not match themselves: look up before adding the anchor's n-grams
        best = None
        for n in NS:
            if end + 1 < n:
                continue
            j = idx[n].get(hash(tuple(ctx[end + 1 - n:end + 1])))
            if j is not None and j < end and ctx[j + 1 - n:j + 1] == ctx[end + 1 - n:end + 1]:
                best = (n, j)
                break
        res.append((best[0], ctx[best[1] + 1:best[1] + 1 + cap]) if best else (0, []))
        add(end)
        done = end + 1
    return res


def selftest():
    """A counter-example: the output repeats a 10-token run X whose first copy lies between two anchors. At the round whose
    anchor ends the fourth token of the second copy, the lookup must find the first copy (n = 4) and propose the rest of X."""
    prompt = list(range(100, 132))
    X = list(range(1, 11))
    out = [50, 51] + X + [60, 61, 62] + X + [70, 71]
    # anchors: 50 (0), then a round accepting 11 tokens lands on X[9] (11), then 61 (13), 62 (14), then X[3] of the 2nd copy (18)
    rounds = [{"pos": len(prompt) + k, "accepted": 0, "drafts": []} for k in (0, 11, 13, 14, 18)]
    new = lookups(prompt, out, rounds, 16)
    old = lookups(prompt, out, rounds, 16, anchor_only=True)
    want = X[4:]
    ok = new[4][0] >= 4 and new[4][1][:len(want)] == want and old[4][0] < 4
    print("selftest %s: fixed (n=%d, proposal %s); anchor-only (n=%d)" % ("ok" if ok else "FAILED", new[4][0], new[4][1][:6],
                                                                           old[4][0]))
    return ok


def run(js, ids):
    d = json.load(open(js))
    s = d["spec"]
    prompt = load_ids(ids)
    if "tokens" not in s:
        return "%s: no spec tokens, skipped" % js.split("/")[-1]
    out = s["tokens"]
    P = s["rounds"][0]["pos"]
    if P != len(prompt):
        return "%s: prompt length %d != first round pos %d, skipped" % (js, len(prompt), P)
    looks = lookups(prompt, out, s["rounds"], max(CAPS), ANCHOR_ONLY)
    res = {cap: [] for cap in CAPS}
    ctx_prop = {}
    a_d, hits = [], 0
    for r, (nm, prop) in zip(s["rounds"], looks):
        k = r["pos"] - P
        fut = out[k + 1:]
        for cap in res:
            a = 0
            if nm >= 2:
                p = prop[:cap]
                while a < len(p) and a < len(fut) and p[a] == fut[a]:
                    a += 1
                ctx_prop[(r["pos"], cap)] = p
            res[cap].append((a, nm))
        if nm >= 4:
            hits += 1
        a_d.append(r["accepted"])
    n = len(a_d)
    # cost model (ms): verify by width from window 45 (production v3.0.436, qwen4-prof); widths above 8 extrapolated at +0.84 ms
    # per row (the w7 -> w8 step); a DFlash2 draft 1.0 ms; a lookup proposal 0.05 ms of host time.
    vt = V200 if P >= 32768 else V8
    ver = lambda w: vt[min(w, 8) - 1] + 0.84 * max(0, w - 8)
    widths = [len(r["drafts"]) + 1 for r in s["rounds"]]
    base_ms = sum(1.0 + ver(w) for w in widths)
    base_tok = sum(a_d) + n
    lines_c = []
    for cap in res:
        for L in (4, 8, 16):
            ms = tok = 0
            for (a_s, nm), a, w, r in zip(res[cap], a_d, widths, s["rounds"]):
                if nm >= L:
                    # v3.0.452: the verify width is the proposal's length (v3.0.440 charged the full cap even when the
                    # proposal ran into the end of the context and was shorter)
                    ms += 0.05 + ver(len(ctx_prop[(r["pos"], cap)]) + 1); tok += a_s + 1
                else:
                    ms += 1.0 + ver(w); tok += a + 1
            lines_c.append("  cost cap %2d, lookup when n >= %2d: %.3f ms/token vs DFlash2 %.3f (%.1f%%)" % (cap, L, ms / tok, base_ms / base_tok, 100 * (ms / tok * base_tok / base_ms - 1)))
    # realisable without hindsight: DFlash2's drafts d; when the lookup proposal starts with all of d, extend d with the lookup
    # continuation up to the cap (one linear draft, verified as usual).
    for cap in (8, 16):
        ms = tok = 0
        ext = 0
        for r, (a_s, nm) in zip(s["rounds"], res[cap]):
            k = r["pos"] - P
            d = r["drafts"]
            fut = out[k + 1:]
            comb = d
            if nm >= 2:
                c2 = ctx_prop.get((r["pos"], cap))
                if c2 is not None and len(c2) > len(d) and c2[:len(d)] == d:
                    comb = c2; ext += 1
            a = 0
            while a < len(comb) and a < len(fut) and comb[a] == fut[a]:
                a += 1
            ms += 1.0 + ver(len(comb) + 1); tok += a + 1
        lines_c.append("  agree-extend cap %2d: extended %.1f%% of rounds; %.2f tokens/round; %.3f ms/token vs DFlash2 %.3f (%.1f%%)" % (
            cap, 100 * ext / n, tok / n, ms / tok, base_ms / base_tok, 100 * (ms / tok * base_tok / base_ms - 1)))
    lines = ["%s: %d rounds, %d output tokens; DFlash2 %.2f tokens/round; lookup hit (n >= 4) %.1f%% of rounds" % (
        js.split("/")[-1], n, len(out), (sum(a_d) + n) / n, 100 * hits / n)]
    for cap, v in res.items():
        better = [(x[0], y) for x, y in zip(v, a_d) if x[0] > y]
        orc = sum(max(x[0], y) for x, y in zip(v, a_d)) + n
        lines.append("  cap %2d: a_S > a_D in %.1f%% of rounds (mean gain %.2f); oracle %.2f tokens/round (+%.1f%%); lookup alone %.2f" % (
            cap, 100 * len(better) / n, (sum(x - y for x, y in better) / len(better)) if better else 0, orc / n,
            100 * (orc / (sum(a_d) + n) - 1), (sum(x[0] for x in v) + n) / n))
    return "\n".join(lines + lines_c)


def cap7(pairs):
    """v3.0.453: the feasible cap (7 drafts, verify width 8) pooled over the trajectories; see the module docstring."""
    cap = 7
    tot = {}
    trig = {4: 0, 8: 0, 16: 0}
    rounds = 0
    add = lambda k, v: tot.__setitem__(k, tot.get(k, 0) + v)
    for js, ids in pairs:
        s = json.load(open(js))["spec"]
        if "tokens" not in s:
            continue
        prompt, out = load_ids(ids), s["tokens"]
        P = s["rounds"][0]["pos"]
        if P != len(prompt):
            continue
        vt = V200 if P >= 32768 else V8
        ver = lambda w: vt[min(w, 8) - 1] + 0.84 * max(0, w - 8)
        for r, (nm, prop) in zip(s["rounds"], lookups(prompt, out, s["rounds"], cap)):
            rounds += 1
            fut = out[r["pos"] - P + 1:]
            d, ad = r["drafts"], r["accepted"]
            w = len(d) + 1
            add("base_ms", 1.0 + ver(w))
            add("base_tok", ad + 1)
            a = 0
            while a < len(prop) and a < len(fut) and prop[a] == fut[a]:
                a += 1
            for L in (4, 8, 16):
                if nm >= L:
                    trig[L] += 1
                    add("ms%d" % L, 0.05 + ver(len(prop) + 1))
                    add("tok%d" % L, a + 1)
                else:
                    add("ms%d" % L, 0.05 + 1.0 + ver(w))
                    add("tok%d" % L, ad + 1)
            comb = prop[:cap] if nm >= 2 and len(prop) > len(d) and prop[:len(d)] == d else d
            b = 0
            while b < len(comb) and b < len(fut) and comb[b] == fut[b]:
                b += 1
            add("ms_ext", 0.05 + 1.0 + ver(len(comb) + 1))
            add("tok_ext", b + 1)
    base = tot["base_ms"] / tot["base_tok"]
    lines = ["cap 7 (verify width 8), %d rounds pooled: DFlash2 %.3f ms/token" % (rounds, base)]
    for L in (4, 8, 16):
        lines.append("  root replacement when n >= %2d: %+.2f%% (%d rounds use the lookup)" % (
            L, 100 * (tot["ms%d" % L] / tot["tok%d" % L] / base - 1), trig[L]))
    lines.append("  agree-extend: %+.2f%%" % (100 * (tot["ms_ext"] / tot["tok_ext"] / base - 1)))
    return "\n".join(lines)


if __name__ == "__main__":
    args = sys.argv[1:]
    if args == ["--selftest"]:
        sys.exit(0 if selftest() else 1)
    if args and args[0] == "--cap7":
        print(cap7([a.split(":") for a in args[1:]]))
        sys.exit(0)
    if args and args[0] == "--anchor-only":
        ANCHOR_ONLY = True
        args = args[1:]
    print("indexing: %s" % ("anchors only (v3.0.440)" if ANCHOR_ONLY else "every output position (v3.0.452)"))
    for a in args:
        js, ids = a.split(":")
        print(run(js, ids))

#!/usr/bin/env python3
"""L4 LP-5 (v3.0.440): an offline upper bound for a suffix / prompt-lookup draft beside DFlash2, from qwen4-spec JSONs that keep
every round (pos, anchor, drafts, accepted) and the prompt ids. At each DFlash2 round the context is the prompt plus the output up
to and including the anchor; the lookup takes the longest n in (32, 16, 8, 4, 2) whose last n context tokens occurred before, at
their most recent earlier occurrence, and proposes the tokens that followed (at most CAP). a_S = the proposal's common prefix with
the real output after the anchor (positions past the end of the output are censored: the count stops there). Per prompt: DFlash2
tokens per round, lookup hit rounds (n >= 4), rounds where a_S > a_D, and the oracle tokens per round with max(a_D, a_S) at each
DFlash2 round (an upper bound: it keeps DFlash2's round boundaries and picks the better source with hindsight).
usage: lp5_oracle.py <spec.json>:<prompt.ids> ..."""
import json
import sys

NS = (32, 16, 8, 4, 2)
V200 = (5.36, 6.47, 7.58, 8.36, 9.27, 9.95, 10.74, 11.58)
V8 = (4.89, 5.94, 7.11, 7.95, 8.82, 9.54, 10.31, 11.07)


def load_ids(p):
    t = open(p).read().replace(",", " ").split()
    return [int(x) for x in t if x.lstrip("-").isdigit()]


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
    ctx = list(prompt)
    idx = {n: {} for n in NS}

    def add(i):  # index the n-gram ending at position i (inclusive) -> i
        for n in NS:
            if i + 1 >= n:
                idx[n][hash(tuple(ctx[i + 1 - n:i + 1]))] = i

    for i in range(len(ctx)):
        add(i)
    res = {8: [], 16: []}
    ctx_prop = {}
    a_d, hits = [], 0
    for r in s["rounds"]:
        k = r["pos"] - P  # index of the anchor in out
        while len(ctx) < P + k + 1:
            ctx.append(out[len(ctx) - P])
        # the newest n-grams must not match themselves: look up before adding the anchor's n-grams
        end = len(ctx) - 1
        best = None
        for n in NS:
            if end + 1 < n:
                continue
            j = idx[n].get(hash(tuple(ctx[end + 1 - n:end + 1])))
            if j is not None and j < end and ctx[j + 1 - n:j + 1] == ctx[end + 1 - n:end + 1]:
                best = (n, j)
                break
        fut = out[k + 1:]
        for cap in res:
            a = 0
            if best and best[0] >= 2:
                prop = ctx[best[1] + 1:best[1] + 1 + cap]
                while a < len(prop) and a < len(fut) and prop[a] == fut[a]:
                    a += 1
            res[cap].append((a, best[0] if best else 0))
            if best:
                ctx_prop[(r["pos"], cap)] = ctx[best[1] + 1:best[1] + 1 + cap]
        if best and best[0] >= 4:
            hits += 1
        a_d.append(r["accepted"])
        # index everything up to the anchor now
        for i in range(end, len(ctx)):
            add(i)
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
                    k = r["pos"] - P
                    plen = min(cap, max(1, a_s + 1))  # proposal length is unknown here; charge the full cap below
                    ms += 0.05 + ver(cap + 1); tok += a_s + 1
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


for a in sys.argv[1:]:
    js, ids = a.split(":")
    print(run(js, ids))

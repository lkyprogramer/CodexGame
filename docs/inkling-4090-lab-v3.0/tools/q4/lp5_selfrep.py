#!/usr/bin/env python3
"""LP-5b (v3.0.452): how much of real generated output a prompt-lookup / suffix draft could take from the output itself, from
the production request log (request_end: tokens, rounds, accepted, decode_ms, prompt_tokens, mode). The prompt is not logged,
so the context is the output only: a lower bound on lookup hits for agent / tool traffic, where repeats of the prompt are common.
Per request, a greedy pass: at position p the context is tokens[:p], indexed at every position (the v3.0.452 fix); the longest
n in (32, 16, 8, 4) whose last n tokens occurred earlier gives a proposal (up to CAP = 16 tokens after the most recent earlier
occurrence); a = its common prefix with tokens[p:]. With n >= G (G = 4, 8, 16) and a >= 1 the pass jumps a + 1 tokens (a lookup
run), else 1. Reported per output-length bucket, finish reason and mode (aggregates only: the log holds user traffic, nothing per request is printed):
- coverage: the share of output tokens inside lookup runs with a >= 8 and a >= 16 (DFlash2's block is 8, so at most 8 tokens a round);
- DFlash2 tokens per round and ms per round, from the log;
- an optimistic round saving: each lookup run of a tokens with a >= 8 replaces a / r_D DFlash2 rounds (r_D: that request's
  tokens per round) by one lookup round; the share of rounds saved. Optimistic because DFlash2 accepts more than r_D on
  repetitive spans and a 17-wide verify costs more than an average round (window 45: width 8 -> 16 is about +60%);
- a no-hindsight policy (gate n >= G) at cap 7, the widest proposal the API session verifies (v3.0.453; v3.0.452 used caps
  8 / 16): every gated position becomes a lookup round, failures included, charged by the window 59 verify widths relative to
  a propose + width-8 DFlash2 round, every round paying 0.05 ms for the lookup; the change in decode time against the measured
  DFlash2 rounds, DFlash2 at its average rate on the remaining tokens (favours the lookup: the tokens it leaves are the harder ones).
usage: lp5_selfrep.py <requests.jsonl> ..."""
import collections
import json
import sys

NS = (32, 16, 8, 4)
CAP = 16
GATES = (4, 8, 16)
BUCKETS = ((1, 256), (257, 1024), (1025, 4096), (4097, 10 ** 9))


def runs(toks, gate):
    """lookup runs (a) of a greedy pass with the gate: list of accepted lengths a >= 1."""
    idx = {n: {} for n in NS}
    out = []
    p = 1
    done = 0

    def add(i):
        for n in NS:
            if i + 1 >= n:
                idx[n][tuple(toks[i + 1 - n:i + 1])] = i

    while p < len(toks):
        for i in range(done, p - 1):  # n-grams ending before the last context token
            add(i)
        done = max(done, p - 1)
        end = p - 1
        best = None
        for n in NS:
            if n < gate or end + 1 < n:
                continue
            j = idx[n].get(tuple(toks[end + 1 - n:end + 1]))
            if j is not None and j < end:
                best = j
                break
        a = 0
        if best is not None:
            prop = toks[best + 1:min(best + 1 + CAP, p)]
            while a < len(prop) and p + a < len(toks) and prop[a] == toks[p + a]:
                a += 1
        if a >= 1:
            out.append(a)
            p += a + 1
        else:
            p += 1
    return out


# v3.0.453: window 59 arm P (the v3.0.445 configuration) verify ms by width 1..8; the policy runs at cap 7 (verify width 8, the
# API session's limit: the draft block with the anchor); v3.0.452 ran caps 8 / 16 (widths 9 / 17), which the session cannot verify.
W59_200K = (5.16, 6.23, 7.13, 7.74, 8.22, 8.72, 9.22, 9.78)
W59_8K = (4.66, 5.69, 6.59, 7.27, 7.75, 8.29, 8.76, 9.24)
CAP_API = 7
DRAFTS_MS = (1.0, 1.56)  # a DFlash2 propose: v3.0.440's 1.0 ms and the measured 1.56 ms (plan v3.0.44x)


def policy(toks, gate, cap):
    """No hindsight: at a round start p, if the longest match has n >= gate, a lookup round (proposal up to cap tokens, a its
    accepted prefix, a + 1 tokens, failures included); else the position is left to DFlash2. Returns (lookup rounds as
    (proposal length, a), tokens left to DFlash2)."""
    idx = {n: {} for n in NS}
    out = []
    p, done, left = 1, 0, 1

    def add(i):
        for n in NS:
            if i + 1 >= n:
                idx[n][tuple(toks[i + 1 - n:i + 1])] = i

    while p < len(toks):
        for i in range(done, p - 1):
            add(i)
        done = max(done, p - 1)
        end = p - 1
        best = None
        for n in NS:
            if n < gate or end + 1 < n:
                continue
            j = idx[n].get(tuple(toks[end + 1 - n:end + 1]))
            if j is not None and j < end:
                best = j
                break
        if best is None:
            p += 1
            left += 1
            continue
        prop = toks[best + 1:min(best + 1 + cap, p)]
        a = 0
        while a < len(prop) and p + a < len(toks) and prop[a] == toks[p + a]:
            a += 1
        out.append((len(prop), a))
        p += a + 1
    return out, left


def main():
    agg = collections.defaultdict(lambda: collections.defaultdict(float))
    for path in sys.argv[1:]:
        for line in open(path):
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if r.get("event") != "request_end":
                continue
            d = r.get("data", {})
            t = d.get("tokens")
            if not isinstance(t, list) or len(t) < 16 or not d.get("rounds"):
                continue
            L = len(t)
            b = next(f"{lo}-{hi if hi < 10 ** 9 else 'inf'}" for lo, hi in BUCKETS if lo <= L <= hi)
            fin = str(d.get("finish"))[:16]
            keys = (b, "all", "finish=" + fin, "mode=" + str(d.get("mode"))[:24], "finish=%s,%s" % (fin, b))
            for key in keys:
                g = agg[key]
                g["requests"] += 1
                g["tokens"] += L
                g["rounds"] += d["rounds"]
                g["decode_ms"] += d.get("decode_ms") or 0.0
            rd = L / d["rounds"]
            for G in GATES:
                rs = runs(t, G)
                c8 = sum(a + 1 for a in rs if a >= 8)
                c16 = sum(a + 1 for a in rs if a >= 16)
                saved = sum(max(0.0, (a + 1) / rd - 1) for a in rs if a >= 8)
                for key in keys:
                    g = agg[key]
                    g[f"cov8_g{G}"] += c8
                    g[f"cov16_g{G}"] += c16
                    g[f"saved_g{G}"] += saved
                    g[f"lookup_rounds_g{G}"] += len(rs)
            cd = (d.get("decode_ms") or 0.0) / d["rounds"]
            vt = W59_200K if (d.get("prompt_tokens") or 0) >= 32768 else W59_8K
            for G in (4, 8, 16):
                lk, left = policy(t, G, CAP_API)
                for dr in DRAFTS_MS:
                    # a lookup round: the measured DFlash2 round scaled by (lookup 0.05 ms + verify at its width) / (propose +
                    # verify at width 8); a DFlash2 round also pays the 0.05 ms lookup that was tried first
                    den = dr + vt[7]
                    new = sum(cd * (0.05 + vt[pl]) / den for pl, a in lk) + left / rd * cd * (1 + 0.05 / den)
                    for key in keys:
                        agg[key][f"p_base_{G}_{dr}"] += L / rd * cd
                        agg[key][f"p_new_{G}_{dr}"] += new
                for key in keys:
                    g = agg[key]
                    g[f"p_rounds_{G}"] += len(lk)
                    g[f"p_tok_{G}"] += sum(a + 1 for pl, a in lk)
                    g[f"p_fail_{G}"] += sum(1 for pl, a in lk if a == 0)
    print("bucket (output tokens) | requests | tokens | DFlash2 tok/round | ms/round | gate n>=G: cover a>=8, cover a>=16, optimistic rounds saved")
    order = lambda k: (0 if k[0].isdigit() else 1 if k == "all" else 2, int(k.split("-")[0]) if k[0].isdigit() else 0, k)
    for key in sorted(agg, key=order):
        g = agg[key]
        cells = []
        for G in GATES:
            cells.append("G%d: %.1f%%, %.1f%%, %.1f%%" % (G, 100 * g[f"cov8_g{G}"] / g["tokens"], 100 * g[f"cov16_g{G}"] / g["tokens"],
                                                       100 * g[f"saved_g{G}"] / g["rounds"]))
        print("%s | %d | %d | %.2f | %.2f | %s" % (key, g["requests"], g["tokens"], g["tokens"] / g["rounds"],
                                                  g["decode_ms"] / g["rounds"], "; ".join(cells)))
    print()
    print("policy at cap 7 (no hindsight, failures charged, the lookup tried every round): bucket | gate n>=G: decode ms change vs"
          " the measured DFlash2 rounds with a 1.0 / 1.56 ms propose (DFlash2 at its average rate on the other tokens); tokens per"
          " lookup round; lookup rounds that accepted 0")
    for key in sorted(agg, key=order):
        g = agg[key]
        cells = []
        for G in (4, 8, 16):
            cells.append("G%d: %+.1f%% / %+.1f%%, %.2f tok/round, fail %.0f%%" % (
                G, *(100 * (g[f"p_new_{G}_{dr}"] / g[f"p_base_{G}_{dr}"] - 1) for dr in DRAFTS_MS),
                g[f"p_tok_{G}"] / max(1, g[f"p_rounds_{G}"]), 100 * g[f"p_fail_{G}"] / max(1, g[f"p_rounds_{G}"])))
        print("%s | %s" % (key, "; ".join(cells)))

def selftest():
    X = list(range(1, 21))
    t = [90, 91] + X + [95, 96] + X + [97]
    rs = runs(t, 8)
    ok = any(a >= 11 for a in rs)  # the second copy of X is found from its 8th token on (gate n >= 8): 12 tokens follow
    print("selftest %s: runs %s" % ("ok" if ok else "FAILED", rs))
    return ok


if __name__ == "__main__":
    if sys.argv[1:] == ["--selftest"]:
        sys.exit(0 if selftest() else 1)
    main()

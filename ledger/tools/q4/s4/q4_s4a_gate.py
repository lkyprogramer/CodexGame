#!/usr/bin/env python3
"""v3.0.490 S4-a server gate from four lab request logs (ASTRAL_REQUEST_LOG_ROUNDS=1), the 102-request replay run in order
S1 N1 S2 N2 (S: ASTRAL_Q4_SAMPLE_SEL=1, N: =0). Per request (request_end lines in replay order): decode_ms, prefill_ms and
the sum of round_log propose_us + verify_us. S = mean of S1, S2 and N = mean of N1, N2 per request; ratio = sum S / sum N with
a paired bootstrap 95% interval over requests (10,000 resamples, seed 490). Also each arm's totals, the S1/S2 and N1/N2 ratios
(run-to-run noise), and the per-width mean round time.
Usage: python3 -I q4_s4a_gate.py <dir>   (reads <dir>/{S1,N1,S2,N2}_requests.jsonl)"""
import collections, json, random, sys
D = sys.argv[1]
arms = {}
for a in ("S1", "N1", "S2", "N2"):
    rows = []
    for line in open("%s/%s_requests.jsonl" % (D, a)):
        d = json.loads(line)
        if d.get("event") != "request_end":
            continue
        x = d["data"]
        rl = x.get("round_log") or []
        w = collections.defaultdict(list)
        for r in rl:
            w[1 + len(r[1])].append(r[4] + r[5])
        rows.append({"decode": x.get("decode_ms") or 0.0, "prefill": x.get("prefill_ms") or 0.0, "rounds": len(rl), "round_us": sum(r[4] + r[5] for r in rl), "w": w})
    arms[a] = rows
n = min(len(v) for v in arms.values())
print("requests per arm: %s (using %d)" % ({a: len(v) for a, v in arms.items()}, n))
same_rounds = sum(1 for i in range(n) if len({arms[a][i]["rounds"] for a in arms}) == 1)
print("requests with the same round count in all four arms: %d of %d" % (same_rounds, n))
def tot(a, k):
    return sum(arms[a][i][k] for i in range(n))
for k in ("round_us", "decode", "prefill"):
    print("%-9s S1 %.1f  N1 %.1f  S2 %.1f  N2 %.1f   S1/S2 %.4f  N1/N2 %.4f" % (k, tot("S1", k) / 1e3 if k == "round_us" else tot("S1", k), tot("N1", k) / 1e3 if k == "round_us" else tot("N1", k), tot("S2", k) / 1e3 if k == "round_us" else tot("S2", k), tot("N2", k) / 1e3 if k == "round_us" else tot("N2", k), tot("S1", k) / tot("S2", k), tot("N1", k) / tot("N2", k)))
rng = random.Random(490)
for k in ("round_us", "decode", "prefill"):
    s = [(arms["S1"][i][k] + arms["S2"][i][k]) / 2 for i in range(n)]
    m = [(arms["N1"][i][k] + arms["N2"][i][k]) / 2 for i in range(n)]
    ratio = sum(s) / sum(m)
    bs = []
    for _ in range(10000):
        idx = [rng.randrange(n) for _ in range(n)]
        bs.append(sum(s[i] for i in idx) / sum(m[i] for i in idx))
    bs.sort()
    print("%-9s ratio S/N %.4f  95%% CI [%.4f, %.4f]  saving %.1f ms over the set" % (k, ratio, bs[249], bs[9749], (sum(m) - sum(s)) / (1e3 if k == "round_us" else 1)))
rs = sum(arms[a][i]["rounds"] for a in ("S1", "S2") for i in range(n)) / 2
print("rounds per arm %.0f; mean round us S %.1f N %.1f; saving per round %.1f us" % (rs, (tot("S1", "round_us") + tot("S2", "round_us")) / 2 / rs, (tot("N1", "round_us") + tot("N2", "round_us")) / 2 / rs, ((tot("N1", "round_us") + tot("N2", "round_us")) - (tot("S1", "round_us") + tot("S2", "round_us"))) / 2 / rs))
for wd in range(1, 9):
    sv = [x for a in ("S1", "S2") for i in range(n) for x in arms[a][i]["w"].get(wd, [])]
    nv = [x for a in ("N1", "N2") for i in range(n) for x in arms[a][i]["w"].get(wd, [])]
    if sv and nv:
        print("  width %d  rounds %5d  S %7.1f  N %7.1f  diff %6.1f us" % (wd, len(sv) // 2, sum(sv) / len(sv), sum(nv) / len(nv), sum(nv) / len(nv) - sum(sv) / len(sv)))
print("cold (first request) prefill_ms: S1 %.1f S2 %.1f N1 %.1f N2 %.1f" % tuple(arms[a][0]["prefill"] for a in ("S1", "S2", "N1", "N2")))

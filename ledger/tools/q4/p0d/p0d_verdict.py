#!/usr/bin/env python3
"""v3.0.493 P0 deployment gate, stage 1 verdict from the raw files (criteria in p0d_stage1.sh). Usage: p0d_verdict.py <dir>"""
import json, re, sys
D = sys.argv[1]
ok = True


def crit(name, good, text):
    global ok
    ok &= bool(good)
    print("%s %s: %s" % ("PASS" if good else "FAIL", name, text))


st = open(D + "/STATUS").read()
t = open(D + "/selftest.txt").read()
m = re.search(r"(\d+) / (\d+) cases passed", t)
crit("selftest", m and m.group(1) == m.group(2) and int(m.group(1)) > 0 and "selftest rc=0" in st, m.group(0) if m else "no summary line")
try:
    turns = json.load(open(D + "/score.json"))["turns"]
    sc = [r["score"] for r in turns if r.get("score")]
    worst = max(abs(s[k]["mean_delta"]) for s in sc for k in ("reuse", "split", "p0_prefix"))
    agree = min(s[k]["argmax_agree"] for s in sc for k in ("reuse", "split", "p0_prefix"))
    crit("score", "score rc=0" in st and len(sc) == 2 and all(r["replay_bitwise"] for r in turns) and worst <= 0.01 and agree >= 0.97,
         "%d scored turns, %s positions, cold NLL %s, replay bitwise %s, worst |mean delta| %.2e, lowest argmax agreement %.4f" % (
             len(sc), [s["positions"] for s in sc], ["%.5f" % s["cold_mean_nll"] for s in sc], [r["replay_bitwise"] for r in turns], worst, agree))
except (OSError, ValueError, KeyError) as e:
    crit("score", False, repr(e))
for n in "NP":
    s = open(D + "/same_%s.txt" % n).read().strip()
    crit("replay " + n, s == "requests 102, same deltas 102, differing []", s)
arms = {}
for n in "NP":
    rows = []
    for l in open(D + "/%s_replay_requests.jsonl" % n):
        x = json.loads(l)
        if x.get("event") == "request_end":
            d = x["data"]
            rl = d.get("round_log") or []
            rows.append((sum(r[4] + r[5] for r in rl), d.get("prefill_ms") or 0.0, len(rl)))
    arms[n] = rows
crit("request count", len(arms["N"]) == len(arms["P"]) == 102 and all(a[2] == b[2] for a, b in zip(arms["N"], arms["P"])), "N %d, P %d; equal round counts" % (len(arms["N"]), len(arms["P"])))
su = lambda n, k: sum(r[k] for r in arms[n])
rr, pr = su("N", 0) / su("P", 0), su("N", 1) / su("P", 1)
crit("round time N/P", rr <= 1.01, "%.4f (%.1f / %.1f us a round, %d rounds)" % (rr, su("N", 0) / su("N", 2), su("P", 0) / su("P", 2), su("N", 2)))
crit("prefill N/P", pr <= 1.03, "%.4f" % pr)
c = open(D + "/N_check.txt").read().splitlines()
crit("http check N", sum(l.startswith("PASS") for l in c) == 12 and not any(l.startswith("FAIL") for l in c), "%d PASS of 12" % sum(l.startswith("PASS") for l in c))
crit("panic", len(re.findall(r"panic lines 0\b", st)) == 2, "no panic line in either server log")
print("VERDICT " + ("PASS" if ok else "FAIL"))
sys.exit(0 if ok else 1)

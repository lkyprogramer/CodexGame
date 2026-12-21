#!/usr/bin/env python3
"""v3.0.489 S4 step 1: per-round wall time from a lab request log with ASTRAL_REQUEST_LOG_ROUNDS=1 (round_log entries
[c0, drafts, accepted, kept, propose_us, verify_us, lookup]): rounds, mean propose / verify / total us, by width.
Usage: python3 -I q4_s4_rounds.py <requests.jsonl>"""
import collections, json, sys
by = collections.defaultdict(list)
for line in open(sys.argv[1]):
    d = json.loads(line)
    if d.get("event") != "request_end":
        continue
    for r in d["data"].get("round_log") or []:
        by[1 + len(r[1])].append((r[4], r[5], r[6]))
allr = [x for v in by.values() for x in v]
n = len(allr)
print("rounds %d  propose mean %.1f us  verify mean %.1f us  total %.1f us  lookup rounds %d" % (n, sum(x[0] for x in allr) / n, sum(x[1] for x in allr) / n, sum(x[0] + x[1] for x in allr) / n, sum(x[2] for x in allr)))
for w in sorted(by):
    v = by[w]
    print("  width %d  rounds %5d  propose %7.1f  verify %7.1f" % (w, len(v), sum(x[0] for x in v) / len(v), sum(x[1] for x in v) / len(v)))

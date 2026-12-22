#!/usr/bin/env python3
"""KV-2: round and prefill time of two arms of a gate on the Pi set, from the request logs.
Usage: kv2_verdict.py <dir> <arm> <base arm>"""
import json, sys


def rows(path):
    r = []
    for x in map(json.loads, open(path)):
        d = x.get("data", {})
        if x.get("event") == "request_end" and "prompt_tokens" in d:
            rl = d.get("round_log") or []
            r.append((sum(a[4] + a[5] for a in rl), d.get("prefill_ms") or 0.0, len(rl), d["decode_ms"], d["prompt_tokens"], d["reused_tokens"]))
    return r


s = lambda r, k: sum(a[k] for a in r)
n, p = (rows("%s/%s_pi_requests.jsonl" % (sys.argv[1], a)) for a in sys.argv[2:4])
a, b, c = s(n, 0) / s(p, 0), s(n, 1) / s(p, 1), s(n, 3) / s(p, 3)
ok = len(n) == len(p) == 102 and s(n, 2) == s(p, 2) and [x[4:] for x in n] == [x[4:] for x in p] and a <= 1.01 and b <= 1.03
print("%s %s/%s: requests %d / %d, rounds %d / %d; round time %.4f (%.1f / %.1f us); prefill %.4f; whole decode %.4f" % (
    "PASS" if ok else "FAIL", sys.argv[2], sys.argv[3], len(n), len(p), s(n, 2), s(p, 2), a, s(n, 0) / s(n, 2), s(p, 0) / s(p, 2), b, c))

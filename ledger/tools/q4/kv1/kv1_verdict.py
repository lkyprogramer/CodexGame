#!/usr/bin/env python3
"""KV-1: N (KV pool) against P (production binary) on the Pi set and the interleaved set, from the request logs.
Usage: verdict.py <N dir> <P dir>"""
import json, sys


def rows(path):
    r = []
    for x in map(json.loads, open(path)):
        d = x.get("data", {})
        if x.get("event") == "request_end" and "prompt_tokens" in d:
            rl = d.get("round_log") or []
            r.append((sum(a[4] + a[5] for a in rl), d.get("prefill_ms") or 0.0, len(rl), d["park_ms"] + (d.get("grow_ms") or 0.0), d["decode_ms"], d["prompt_tokens"], d["reused_tokens"]))
    return r


s = lambda r, k: sum(a[k] for a in r)
for x in ("pi", "mix"):
    n, p = rows("%s/N_%s_requests.jsonl" % (sys.argv[1], x)), rows("%s/P_%s_requests.jsonl" % (sys.argv[2], x))
    print("%s: requests %d / %d, rounds %d / %d, same prompt and reuse %s; round time N/P %.4f (%.1f / %.1f us); prefill N/P %.4f; switch and map ms %.1f / %.1f" % (
        x, len(n), len(p), s(n, 2), s(p, 2), all(a[5:] == b[5:] for a, b in zip(n, p)), s(n, 0) / s(p, 0), s(n, 0) / s(n, 2), s(p, 0) / s(p, 2), s(n, 1) / s(p, 1), s(n, 3), s(p, 3)))

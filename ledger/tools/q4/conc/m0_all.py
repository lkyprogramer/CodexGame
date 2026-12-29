#!/usr/bin/env python3
"""Stalls and first tokens of every request a load of m0.py started, beside the window its summary counts. usage: m0_all.py <dir> [<dir> ...]

m0.py counts the requests that ended before the first session was done, so a request that crosses that end is dropped with its stalls. Rows here:
  window     m0.py's own choice
  steps      every request after the cold prompts, those that cross the end or start after it included
  all        the cold prompts' answers too, while other sessions may still be reading theirs
"rounds" leaves out the gaps of 0 ms between pieces that came in one write, which pull the percentiles down.
"""
import glob, json, os, sys

STEPS = 12


def q(v, f):
    v = sorted(v)
    return v[min(len(v) - 1, int(f * len(v)))] if v else float("nan")


def row(name, X):
    g = [y for x in X for y in x["gaps"]]
    r = [y for y in g if y > 0]
    t = [1e3 * (x["first"] - x["t0"]) for x in X if x["cached"] and x["cached"] > 0.8 * x["prompt"]]
    return "   %-7s n %3d | gap p99 %4.0f max %5.0f ms, over 400 ms %d | rounds p50 %4.1f p99 %4.0f p99.9 %5.0f ms | first token n %d p90 %5.0f max %5.0f ms" % (
        name, len(X), q(g, 0.99), max(g, default=0), sum(y > 400 for y in g), q(r, 0.5), q(r, 0.99), q(r, 0.999), len(t), q(t, 0.9), max(t, default=0))


for d in sys.argv[1:]:
    for p in sorted(glob.glob(d + "/*_m0.jsonl")):
        A = [json.loads(l) for l in open(p)]
        S = sorted({x["session"] for x in A})
        ok = [x for x in A if x["status"] == 200 and x.get("last")]
        failed = sum(x["status"] != 200 or not x.get("finish") for x in A)
        end = min(max((x["last"] for x in ok if x["session"] == k), default=0) for k in S)
        W = [x for x in ok if x["step"] and x["last"] <= end]
        cross = [x for x in ok if x["step"] and x["t0"] <= end < x["last"]]
        print("%s/%s: sessions %d, started %d, failed %d, never started %d, crossing the end %d (longest stall in them %.0f ms), started after it %d" % (
            os.path.basename(d.rstrip("/")), os.path.basename(p)[: -len("_m0.jsonl")], len(S), len(A), failed, len(S) * (STEPS + 1) - len(A), len(cross),
            max((y for x in cross for y in x["gaps"]), default=0), sum(x["step"] > 0 and x["t0"] > end for x in ok)))
        if len(S) > 1:
            print(row("window", W)); print(row("steps", [x for x in ok if x["step"]])); print(row("all", ok))

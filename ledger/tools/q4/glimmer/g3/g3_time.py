#!/usr/bin/env python3
"""v3.0.483 G3: splits each attempt into model and tool time from the capture records, and projects Glimmer to other engine speeds.
usage: g3_time.py <out dir> <gateway dir> [--think high] [--speeds 5000/220,...]
Projection: wall' = wall - model time + new prompt tokens / prefill speed + output tokens / decode speed. Token counts stay as measured; a timeout stays a timeout."""
import glob, json, os, random, sys
out = sys.argv[1]; sys.path.insert(0, sys.argv[2]); import capture_gw as gw
arg = lambda k, d: sys.argv[sys.argv.index(k) + 1] if k in sys.argv else d
think = arg("--think", "high"); speeds = [tuple(map(float, x.split("/"))) for x in arg("--speeds", "5000/220").split(",")]
def rows(f): return [json.loads(l) for l in open(out + "/" + f)]
key = lambda r: (r["arm"], r["task"], r["think"], r["rep"])
ok = {key(r): r["ok"] for r in rows("grades.jsonl")}; R = {key(r): dict(r, ok=ok.get(key(r))) for r in rows("runs.jsonl")}; R = [r for r in R.values() if r["think"] == think and r["ok"] is not None and r["task"] not in arg("--without", "").split(",")]
rec = {a: [] for a in ("qwen", "glimmer")}
for a in rec:
    for d in glob.glob("%s/%s/serve.*/capture" % (out, a)):
        for x in gw.records(d):
            if "times" in x: rec[a].append(x)
    rec[a].sort(key=lambda x: x["ts"])
def usage(x):
    """(new prompt tokens, output tokens) of one request; llama.cpp reports timings, the Qwen4 engine usage with cached_tokens."""
    p = x.get("reply") or {}; t = p.get("timings"); u = p.get("usage") or {}
    if t: return t.get("prompt_n") or 0, t.get("predicted_n") or 0
    return (u.get("prompt_tokens") or 0) - ((u.get("prompt_tokens_details") or {}).get("cached_tokens") or 0), u.get("completion_tokens") or 0
for r in R:
    xs = [x for x in rec[r["arm"]] if r["t0"] <= x["ts"] <= r["t1"]]; r["req"] = len(xs); r["model"] = sum(min(x["times"]["end"], r["t1"] - x["ts"]) for x in xs); us = [usage(x) for x in xs]; r["new"] = sum(u[0] for u in us); r["gen"] = sum(u[1] for u in us); r["nousage"] = sum(1 for u in us if u == (0, 0))
by = {}
for r in R: by.setdefault(r["task"], {}).setdefault(r["arm"], []).append(r)
T = sorted(t for t in by if len(by[t]) == 2)
print("think=%s, %d tasks" % (think, len(T)))
for a in rec:
    x = [r for t in T for r in by[t][a]]; n = len(x); S = lambda k: sum(r[k] for r in x)
    print("%-8s attempts %d, wall %.0f s = model %.0f + tools %.0f (%.0f%% model); per attempt: requests %.1f, new prompt %.0f, output %.0f; requests without usage %d" % (a, n, S("wall"), S("model"), S("wall") - S("model"), 100 * S("model") / S("wall"), S("req") / n, S("new") / n, S("gen") / n, S("nousage")))
def ratio(ts, f):
    v = []
    for a in ("qwen", "glimmer"):
        x = [r for t in ts for r in by[t][a]]; k = sum(r["ok"] for r in x); v.append(sum(f(r) if a == "glimmer" else r["wall"] for r in x) / k if k else float("inf"))
    return v[1] / v[0]
def ci(f, n=10000):
    rnd = random.Random(20261219); v = sorted(ratio([rnd.choice(T) for _ in T], f) for _ in range(n)); return v[int(.025 * n)], v[int(.975 * n) - 1]
print("expected time ratio, measured: %.2f [%.2f, %.2f]" % ((ratio(T, lambda r: r["wall"]),) + ci(lambda r: r["wall"])))
for p, d in speeds:
    f = lambda r: r["wall"] if r["timeout"] else r["wall"] - r["model"] + r["new"] / p + r["gen"] / d
    print("at prefill %.0f, decode %.0f tok/s: %.2f [%.2f, %.2f]" % ((p, d, ratio(T, f)) + ci(f)))
for drop in T:
    ts = [t for t in T if t != drop]; x = ratio(ts, lambda r: r["wall"]); abs(x - ratio(T, lambda r: r["wall"])) > 0.08 and print("  without %s: %.2f" % (drop, x))

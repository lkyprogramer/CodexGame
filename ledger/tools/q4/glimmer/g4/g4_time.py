#!/usr/bin/env python3
"""v3.0.484: time split, prefill and decode of both engines inside the tasks, and Glimmer's time at other engine speeds in seconds per attempt.
usage: g4_time.py <out dir> <gateway dir> <engine request log of Qwen4> [--scen scen.json]
scen.json: {"base": {"prefill": [[ctx, tok/s], ...], "decode": [...]}, "<name>": {...}}. Each request keeps its tokens and its acceptance; its measured prefill and decode times are scaled by base speed / new speed at its context length."""
import glob, json, os, random, sys
out = sys.argv[1]; sys.path.insert(0, sys.argv[2]); import capture_gw as gw
arg = lambda k: sys.argv[sys.argv.index(k) + 1] if k in sys.argv else None
rows = lambda f: [json.loads(l) for l in open(out + "/" + f)]; key = lambda r: (r["arm"], r["task"], r["think"], r["rep"]); ARMS = ("qwen", "glimmer")
ok = {key(r): r["ok"] for r in rows("grades.jsonl")}; R = [r for r in {key(r): dict(r, ok=ok.get(key(r))) for r in rows("runs.jsonl")}.values() if r["ok"] is not None]
eng = {}
for l in open(sys.argv[3]):
    if '"request_end"' in l:
        d = json.loads(l); d = dict(d["data"], request_id=d["request_id"]); eng[(d["request_id"], d.get("prompt_tokens"))] = {k: d.get(k) for k in ("prefill_ms", "decode_ms", "rounds", "accepted", "worker_enqueued_tokens")}  # later boots replace earlier ones
Q = {a: [] for a in ARMS}; lost = 0
for a in ARMS:
    for d in glob.glob("%s/%s/serve.*/capture" % (out, a)):
        for x in gw.records(d):
            if "times" not in x: continue
            p = x.get("reply") or {}; u = p.get("usage") or {}; t = p.get("timings"); q = {"ts": x["ts"], "end": x["times"]["end"], "ctx": u.get("prompt_tokens") or 0, "gen": u.get("completion_tokens") or 0, "cached": (u.get("prompt_tokens_details") or {}).get("cached_tokens") or 0}
            if t: q.update(new=t.get("prompt_n") or 0, pms=t.get("prompt_ms") or 0, dms=t.get("predicted_ms") or 0, dn=t.get("draft_n") or 0, acc=t.get("draft_n_accepted") or 0); q["ctx"] = q["ctx"] or q["new"] + (t.get("cache_n") or 0); q["gen"] = q["gen"] or t.get("predicted_n") or 0
            elif a == "qwen":
                e = eng.get((p.get("id"), u.get("prompt_tokens")))
                if e is None or e["decode_ms"] is None: lost += 1
                else: q.update(new=q["ctx"] - q["cached"], pms=e["prefill_ms"] or 0, dms=e["decode_ms"], rounds=e["rounds"] or 0)
            Q[a].append(q)
    Q[a].sort(key=lambda q: q["ts"])
by = {}
for r in R: r["q"] = [q for q in Q[r["arm"]] if r["t0"] <= q["ts"] <= r["t1"]]; r["model"] = sum(min(q["end"], r["t1"] - q["ts"]) for q in r["q"]); by.setdefault(r["task"], {}).setdefault(r["arm"], []).append(r)
T = sorted(t for t in by if len(by[t]) == 2); S = lambda v: sum(v); print("tasks %d, Qwen4 requests without an engine record: %d" % (len(T), lost))
for a in ARMS:
    x = [r for t in T for r in by[t][a]]; n = len(x); q = [q for r in x for q in r["q"]]; m = [z for z in q if "pms" in z]; w = S(r["wall"] for r in x); mo = S(r["model"] for r in x); pm = S(z["pms"] for z in m) / 1e3; dm = S(z["dms"] for z in m) / 1e3
    print("%-8s %d attempts; per attempt: wall %.1f s = prefill %.1f + decode %.1f + other model time %.1f + tools %.1f; requests %.1f; prompt %.0f tokens, new %.0f, output %.0f" % (a, n, w / n, pm / n, dm / n, (mo - pm - dm) / n, (w - mo) / n, len(q) / n, S(z["ctx"] for z in q) / n, S(z.get("new", 0) for z in q) / n, S(z["gen"] for z in q) / n))
    print("   speed inside the tasks: prefill %.0f tok/s, decode %.1f tok/s" % (S(z["new"] for z in m) / pm, S(max(z["gen"] - 1, 0) for z in m) / dm))
    for lo, hi in ((0, 1000), (1000, 4000), (4000, 16000), (16000, 10**9)):
        y = [z for z in m if lo <= z["new"] < hi and z["pms"] > 0]; y and print("   prefill of %d-%s new tokens: %d requests, %.0f tok/s, %.0f ms each" % (lo, hi if hi < 10**9 else "", len(y), S(z["new"] for z in y) / S(z["pms"] for z in y) * 1e3, S(z["pms"] for z in y) / len(y)))
    for lo, hi in ((0, 8000), (8000, 32000), (32000, 64000), (64000, 10**9)):
        y = [z for z in m if lo <= z["ctx"] < hi and z["gen"] > 1 and z["dms"] > 0]
        if not y: continue
        g = S(z["gen"] - 1 for z in y); d = S(z["dms"] for z in y); rd = S(z.get("rounds", 0) for z in y) or S(z["gen"] - 1 - z.get("acc", 0) for z in y)
        print("   decode at context %d-%s: %d requests, %.1f tok/s, %.1f ms per round, %.2f tokens per round" % (lo, hi if hi < 10**9 else "", len(y), g / d * 1e3, d / rd, g / rd))
def ip(c, x):
    if x <= c[0][0]: return c[0][1]
    for (a, u), (b, v) in zip(c, c[1:]):
        if x <= b: return u + (v - u) * (x - a) / (b - a)
    return c[-1][1]
def exp(ts, a, f): x = [r for t in ts for r in by[t][a]]; k = S(r["ok"] for r in x); return S(f(r) for r in x) / k if k else float("inf")
def ci(f, n=10000): rnd = random.Random(20261219); v = sorted(f([rnd.choice(T) for _ in T]) for _ in range(n)); return v[int(.025 * n)], v[int(.975 * n) - 1]
wall = lambda r: r["wall"]; print("expected time per success, measured: qwen %.0f s, glimmer %.0f s; ratio %.2f [%.2f, %.2f]" % ((exp(T, "qwen", wall), exp(T, "glimmer", wall), exp(T, "glimmer", wall) / exp(T, "qwen", wall)) + ci(lambda ts: exp(ts, "glimmer", wall) / exp(ts, "qwen", wall))))
if arg("--scen"):
    C = json.load(open(arg("--scen"))); B = C["base"]; n = S(len(by[t]["glimmer"]) for t in T)
    for name, c in C.items():
        def f(r): return r["wall"] if r["timeout"] else r["wall"] - S(z["pms"] * (1 - ip(B["prefill"], z["ctx"]) / ip(c["prefill"], z["ctx"])) + z["dms"] * (1 - ip(B["decode"], z["ctx"]) / ip(c["decode"], z["ctx"])) for z in r["q"] if "pms" in z) / 1e3
        g = [r for t in T for r in by[t]["glimmer"]]; p = S(z["pms"] * ip(B["prefill"], z["ctx"]) / ip(c["prefill"], z["ctx"]) for r in g for z in r["q"] if "pms" in z) / 1e3 / n; d = S(z["dms"] * ip(B["decode"], z["ctx"]) / ip(c["decode"], z["ctx"]) for r in g for z in r["q"] if "pms" in z) / 1e3 / n
        print("glimmer at %-22s per attempt: prefill %.1f s, decode %.1f s, wall %.1f s; expected time %.0f s; ratio to qwen %.2f [%.2f, %.2f]" % ((name, p, d, S(f(r) for r in g) / n, exp(T, "glimmer", f), exp(T, "glimmer", f) / exp(T, "qwen", wall)) + ci(lambda ts: exp(ts, "glimmer", f) / exp(ts, "qwen", wall))))

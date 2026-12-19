"""v3.0.482: work and time of the 13 pi tasks x 3, Glimmer (capture records) against Qwen4 (v3.0.454 r3, engine log). Counts only."""
import json, os, re, sys, statistics as s
sys.path.insert(0, os.path.expanduser("~/qwen4-prod/gateway")); import capture_gw as g
R = os.path.expanduser("~/inkling-lab-v3/runs/q4/pa/")
def walls(d): return {m[1]: float(m[2]) for m in re.finditer(r"^(\S+) rc=0 wall=([\d.]+)", open(R + d + "/tasks.txt").read(), re.M)}
a, b = walls("gl_r3"), walls("r3"); k = sorted(set(a) & set(b))
T = {"new": 0, "cache": 0, "out": 0, "pms": 0, "oms": 0, "dn": 0, "da": 0, "req": 0, "model": 0}; seq = []
for r in g.records(R + "gl_r3/capture"):
    t = (r["reply"] or {}).get("timings") or {}; T["req"] += 1; T["model"] += r["times"]["end"]
    for x, y in (("new", "prompt_n"), ("cache", "cache_n"), ("out", "predicted_n"), ("pms", "prompt_ms"), ("oms", "predicted_ms"), ("dn", "draft_n"), ("da", "draft_n_accepted")): T[x] += t.get(y) or 0
    seq.append((t.get("prompt_n") or 0, t.get("cache_n") or 0))
Q = {"req": 0, "prompt": 0, "reused": 0, "out": 0}
for l in open(R + "r3/requests.jsonl"):
    x = json.loads(l)
    if x.get("event") != "request_end": continue
    d = x["data"] if isinstance(x["data"], dict) else json.loads(x["data"]); Q["req"] += 1; Q["prompt"] += d.get("prompt_tokens") or 0; Q["reused"] += d.get("reused_tokens") or 0; Q["out"] += len(d.get("tokens") or [])
big = [x for x in seq if x[0] > 8000]
print("tasks compared %d: wall Glimmer %.0f s, Qwen4 %.0f s, ratio %.2f, median of task ratios %.2f" % (len(k), sum(a[x] for x in k), sum(b[x] for x in k), sum(a[x] for x in k) / sum(b[x] for x in k), s.median(a[x] / b[x] for x in k)))
for p in ("a_high", "a_xhigh", "b."): kk = [x for x in k if x.startswith(p)]; print("  %-8s %.0f / %.0f s = %.2f" % (p, sum(a[x] for x in kk), sum(b[x] for x in kk), sum(a[x] for x in kk) / sum(b[x] for x in kk)))
print("Glimmer: requests %(req)d, new prompt tokens %(new)d, reused %(cache)d, output %(out)d, prompt time %(pms).0f ms, decode time %(oms).0f ms, request time %(model).0f s" % T)
print("  prefill %.0f tok/s, decode %.1f tok/s, accepted/drafted %d/%d; requests with more than 8000 new tokens: %d (%d tokens)" % (T["new"] / T["pms"] * 1e3, T["out"] / T["oms"] * 1e3, T["da"], T["dn"], len(big), sum(x[0] for x in big)))
print("Qwen4: requests %d, new prompt tokens %d, reused %d, output %d" % (Q["req"], Q["prompt"] - Q["reused"], Q["reused"], Q["out"]))
print("work ratio Glimmer/Qwen4: requests %.2f, new prompt %.2f, output %.2f" % (T["req"] / Q["req"], T["new"] / (Q["prompt"] - Q["reused"]), T["out"] / Q["out"]))

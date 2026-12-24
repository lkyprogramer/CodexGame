#!/usr/bin/env python3
"""Is the draft due for another round of training? Counts only; runs on the 4090, on the CPU, beside production.

usage (from $LAB): python3 -IB scratch/retrain/due.py
Reads data/draft-train/state.json (written when a retrained draft is deployed): the day of the newest session it was trained on, the day of the
deployment and the size of the request log then. Due when at least DAYS days have passed and pi sent at least REQS requests since, or when the
drafts kept a round fell below KEPT over at least 1,000 requests (what the draft before kept on 2,208 requests of
2026-12-23 in production).
"""
import collections, datetime, json, os, sys

DAYS, REQS, KEPT = 7, 2000, 1.85
H = os.path.expanduser("~")
sys.path.insert(0, H + "/qwen4-prod/gateway")
import capture_gw as cg

s = json.load(open(H + "/inkling-lab-v3/data/draft-train/state.json"))
utc = lambda t: datetime.datetime.fromtimestamp(t, datetime.timezone.utc)
days = collections.defaultdict(lambda: [0, set()])
for r in cg.records(H + "/capture"):
    if r.get("status") == 200 and r.get("path") == "/v1/chat/completions" and r.get("headers", {}).get("user-agent", "").startswith("pi"):
        d = utc(r["ts"]).strftime("%Y-%m-%d")
        if d >= s["trained_to"]:
            days[d][0] += 1
            days[d][1].add(r.get("session"))
for d, (n, k) in sorted(days.items()):
    print(d, "pi requests", n, "sessions", len(k))
new = sum(n for d, (n, _) in days.items() if d > s["trained_to"])
log, c = H + "/qwen4-prod/logs/requests.jsonl", collections.Counter()
with open(log, "rb") as f:
    f.seek(s["log_bytes"] if os.path.getsize(log) >= s["log_bytes"] else 0)
    for l in f:
        try:
            x = json.loads(l)
        except ValueError:
            continue
        if x.get("event") == "request_end" and x["data"].get("rounds"):
            y = x["data"]
            c.update(n=1, rounds=y["rounds"], accepted=y.get("accepted") or 0, tokens=y.get("worker_enqueued_tokens") or 0, ms=y.get("decode_ms") or 0)
kept = c["accepted"] / c["rounds"] if c["rounds"] else None
if kept is not None:
    print("since the deployment: requests %d, drafts kept a round %.3f, %.3f ms a token" % (c["n"], kept, c["ms"] / max(c["tokens"], 1)))
age = (utc(datetime.datetime.now().timestamp()).date() - datetime.date.fromisoformat(s["deployed"])).days
why = ([f"{age} days and {new} requests"] if age >= DAYS and new >= REQS else []) + ([f"{kept:.3f} drafts kept a round"] if kept is not None and c["n"] >= 1000 and kept < KEPT else [])
print("round", s["round"], "draft", s["draft"], "deployed", s["deployed"], "age", age, "days, new requests", new)
print("DUE: " + ", ".join(why) if why else "not due")

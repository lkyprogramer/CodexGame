"""pi acceptance (v3.0.454): aggregates only, on the 4090, over the production request log: decoding modes, and requests whose answer
(the tokens after </think>) already appeared 3+ times among the previous 50 requests (loops and repeated gate prompts alike).
usage: python3 -IB pa_prodloop.py ~/qwen4-prod/logs/requests.jsonl"""
import json, sys, hashlib, collections
ends = [json.loads(l)["data"] for l in open(sys.argv[1]) if '"request_end"' in l]
modes = collections.Counter(d.get("mode") for d in ends)
hs = []
for d in ends:
    t = d.get("tokens") or []
    j = t.index(248069) if 248069 in t else -1
    hs.append(hashlib.sha1(json.dumps(t[j + 1:]).encode()).hexdigest()[:10] if t else None)
rep = 0
runs = 0
for i, h in enumerate(hs):
    if h is None:
        continue
    win = hs[max(0, i - 50):i]
    if win.count(h) >= 3:
        rep += 1
print("prod requests", len(ends), "modes", dict(modes))
print("requests whose answer already appeared 3+ times in the previous 50 requests:", rep)
print("most repeated answers (count):", [c for _, c in collections.Counter(h for h in hs if h).most_common(5)])

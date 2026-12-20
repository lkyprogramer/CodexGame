#!/usr/bin/env python3
"""v3.0.484: tables from speed.jsonl (speed.py). usage: g4_speed.py <speed.jsonl>
Client side for every engine: prefill = uncached prompt tokens / time to the first token, decode = tokens after the first / time between first and last. Medians; min-max in brackets."""
import json, statistics as S, sys
R = [json.loads(l) for l in open(sys.argv[1])]; bad = [r for r in R if r.get("status") != 200]
labels = list(dict.fromkeys(r["label"] for r in R)); R = [r for r in R if r.get("status") == 200]
f = lambda v, n=1: "%.*f [%.*f-%.*f]" % (n, S.median(v), n, min(v), n, max(v)) if v else "-"
new = lambda r: (r["prompt"] or 0) - (r["cached"] or 0)
acc = lambda x: "%.2f" % (sum(r["engine"]["draft_n_accepted"] or 0 for r in x) / max(1, sum(r["engine"]["draft_n"] or 0 for r in x))) if x and all(r.get("engine") and r["engine"].get("draft_n") for r in x) else "-"
print("failed requests:", len(bad), [(r["label"], r["kind"], r.get("err", "")[:120]) for r in bad[:4]])
for lb in labels:
    x = [r for r in R if r["label"] == lb]; print("== " + lb)
    for z in sorted({r["size"] for r in x if r["kind"] == "prefill"}):
        y = [r for r in x if r["kind"] == "prefill" and r["size"] == z]; print("  prefill ~%d: %d tokens (cached %d), first token %s s, %s tok/s" % (z, S.median(r["prompt"] for r in y), max(r["cached"] or 0 for r in y), f([r["ttft"] for r in y], 2), f([new(r) / r["ttft"] for r in y], 0)))
    for d in sorted({r["depth"] for r in x if r["kind"] == "decode"}):
        y = [r for r in x if r["kind"] == "decode" and r["depth"] == d]; v = [r["decode_tps"] for r in y if r["decode_tps"]]; per = " ".join("%s %.0f" % (n, S.mean(r["decode_tps"] for r in y if r["prompt_name"] == n and r["decode_tps"])) for n in dict.fromkeys(r["prompt_name"] for r in y))
        tot = sum(r["gen"] - 1 for r in y if r["decode_tps"]) / sum((r["gen"] - 1) / r["decode_tps"] for r in y if r["decode_tps"]); print("  decode behind %d tokens: %.1f tok/s overall, %s; %s; accepted %s; first token %s s" % (S.median(r["prompt"] for r in y), tot, f(v), per, acc(y), f([r["ttft"] for r in y], 2)))
    for e in sorted({r["extra"] for r in x if r["kind"] == "cliff"}):
        y = [r for r in x if r["kind"] == "cliff" and r["extra"] == e]; print("  same ending, %d prompt tokens: %.1f tok/s, accepted %s" % (S.median(r["prompt"] for r in y), S.mean(r["decode_tps"] or 0 for r in y), acc(y)))

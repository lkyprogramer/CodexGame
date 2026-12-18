"""pi acceptance (v3.0.454): requests of one task (its label in requests.csv) in the lab request log: count, prompt growth, distinct
answers (the tokens after </think>) and the most repeated ones. Wrote r2/loop.txt (first line) for the looping task.
usage: python3 -IB pa_loopstat.py <run dir> <task label>"""
import csv, json, sys, hashlib, collections
o, lab = sys.argv[1], sys.argv[2]
idx = [int(r["i"]) for r in csv.DictReader(open(o + "/requests.csv")) if r["task"] == lab]
ends = [json.loads(l)["data"] for l in open(o + "/requests.jsonl") if '"request_end"' in l]
sel = [ends[i] for i in idx]
h = collections.Counter()
for d in sel:
    t = d["tokens"] or []
    j = t.index(248069) if 248069 in t else -1
    h[hashlib.sha1(json.dumps(t[j + 1:]).encode()).hexdigest()[:8]] += 1
print("%s: %d requests, prompt %d -> %d tokens, distinct answers %d, most repeated %s" % (lab, len(sel), sel[0]["prompt_tokens"], max(d["prompt_tokens"] for d in sel), len(h), [c for _, c in h.most_common(3)]))

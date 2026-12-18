"""pi acceptance (v3.0.454): a pi session file (.sessions/*.jsonl): entry types, the most frequent tool calls and tool results, the
last three assistant turns (cut short). Wrote r2/loop.txt (from its second line) for the looping task.
usage: python3 -IB pa_sess.py <session jsonl>"""
import json, sys, collections
ls = [json.loads(l) for l in open(sys.argv[1])]
print("entries", len(ls), collections.Counter(o.get("type") for o in ls).most_common(6))
msgs = [o for o in ls if o.get("type") == "message"]
tools = collections.Counter()
errs = collections.Counter()
for o in msgs:
    m = o.get("message") or {}
    if m.get("role") == "assistant":
        for c in m.get("content") or []:
            if c.get("type") == "toolCall":
                a = c.get("arguments") or {}
                tools[(c.get("name"), a.get("path") or a.get("command", "")[:60])] += 1
    if m.get("role") == "toolResult":
        txt = "".join(c.get("text", "") for c in m.get("content") or [] if c.get("type") == "text")
        errs[(m.get("isError"), txt[:110].replace("\n", " "))] += 1
print("tool calls", tools.most_common(8))
print("results", errs.most_common(6))
last = [o for o in msgs if (o.get("message") or {}).get("role") == "assistant"][-3:]
for o in last:
    m = o["message"]
    print("assistant:", [(c.get("type"), (c.get("text") or json.dumps(c.get("arguments")) or "")[:160]) for c in m.get("content") or []])

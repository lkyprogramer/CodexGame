"""4090 only. Classify first changes, keep request bodies and replay IDs private."""
import collections
import json
from pathlib import Path
import re
import sys

prefix, count, out = sys.argv[1:]
sys.path.insert(0, str(Path.home() / "inkling-lab-v3/scratch/v2"))
import capture_gw as gw


def classify(a, b):
    if a == b:
        return "equal"
    if not (isinstance(a, str) and isinstance(b, str)):
        return "structure"
    for label, pattern in [
        ("duration", r"\d+(?:\.\d+)?\s*(?:ms|seconds?|s)\b"),
        ("clock", r"\d+:\d+:\d+(?:\.\d+)?"),
        ("number", r"\d+(?:\.\d+)?"),
        ("path", r"/[^\s]+"),
    ]:
        if re.sub(pattern, "#", a) == re.sub(pattern, "#", b):
            return label
    if sorted(a.splitlines()) == sorted(b.splitlines()):
        return "line_order"
    return "other"


def captures(path, wanted):
    trials = [x for x in map(json.loads, (path/"runs.jsonl").open()) if x['task'] in wanted]
    seen = collections.Counter()
    result = {}
    for cap in (path/"qwen").glob("serve.*/capture"):
        blobs = gw.load_blobs(str(cap))
        for x in sorted(gw.records(str(cap)), key=lambda x: x["ts"]):
            trial = next((r for r in trials if r['t0'] <= x['ts'] <= r['t1']), None)
            if trial is None:
                continue
            t = trial['task']
            seen[t] += 1
            if seen[t] == wanted[t]:
                result[t] = x["reply"]["id"], gw.restore(x, blobs)
    assert result.keys() == wanted.keys()
    return result


def describe(u, v):
    ua, va = u['messages'], v['messages']
    if len(ua) != len(va):
        return "message_count"
    parts = set()
    for x, y in zip(ua, va):
        if x["role"] != y["role"]:
            parts.add("role")
            continue
        if x.get("content") != y.get("content"):
            parts.add(x["role"] + "_" + classify(x.get("content"), y.get("content")))
        if x.get("tool_calls") != y.get("tool_calls"):
            def calls(m):
                return [z["function"] for z in (m.get("tool_calls") or ())]
            if calls(x) != calls(y):
                parts.add("tool_call")
    if u.get('tools') != v.get('tools'):
        parts.add("tools")
    return "+".join(sorted(parts)) or "other_fields"


result = collections.Counter()
for r in range(1, int(count)+1):
    arms = [Path(f"{prefix}_paired_{arm}{r}") for arm in "AB"]
    a,b = [json.loads((p/"fingerprints.json").read_text()) for p in arms]
    left,right = [{x["task"]:x["ok"] for x in map(json.loads,(p/"merged.jsonl").open())} for p in arms]
    wanted = {}
    for t in a:
        for ordinal,(x,y) in enumerate(zip(a[t],b[t]),1):
            if not x or not y:
                result["incomplete"] += 1
                break
            if any(x[k] != y[k] for k in ("prompt","params","output","finish")):
                wanted[t] = ordinal
                break
        else:
            result["equal" if len(a[t])==len(b[t]) else "length"] += 1
    c,d = [captures(p,wanted) for p in arms]
    for t, i in sorted(wanted.items()):
        label = describe(c[t][1],d[t][1])
        result[label] += 1
        if left[t] != right[t]:
            result["split_"+label] += 1
            print(r, t, i, label, int(left[t]), int(right[t]))
    if out != "-":
        for p,cap in zip(arms,[c,d]):
            selected = {cap[t][0]: (t, cap[t][1]) for t in wanted}
            with (Path(out)/"selected.jsonl").open("a") as f:
                for x in map(json.loads,(p/"requests.jsonl").open()):
                    if x["event"] == "request_end" and x["data"].get("phase") == "worker" and x["request_id"] in selected:
                        t,body = selected.pop(x["request_id"])
                        v = x["data"]
                        print(json.dumps([p.name,t,body,v["prompt"],v["tokens"],v["finish"],v["reused_tokens"]]),file=f)
            assert not selected
print(dict(result))

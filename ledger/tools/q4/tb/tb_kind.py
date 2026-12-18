"""v3.0.465: the requests of a lab request log grouped by kind (request id prefix: chatcmpl = /v1/chat/completions, resp =
/v1/responses; and x-openai-subagent), with how many the thinking budget closed and how many ended at the length. Counts only.
usage: python3 -IB tb_kind.py <requests.jsonl>"""
import json, sys
ev = [json.loads(l) for l in open(sys.argv[1])]
kind = {}
for x in ev:
    rid = x.get("request_id") or x.get("data", {}).get("request_id") or ""
    if x["event"] == "request_prompt":
        d = x["data"]
        kind[rid] = (rid.split("-")[0].split("_")[0], d.get("subagent"))
out = {}
for x in ev:
    if x["event"] == "request_end":
        rid = x.get("request_id") or x["data"].get("request_id") or ""
        d = x["data"]
        k = kind.get(rid, ("?", None))
        o = out.setdefault(str(k), [0, 0, 0])
        o[0] += 1
        o[1] += bool(d.get("think_forced"))
        o[2] += d.get("finish") == "length"
for k, v in sorted(out.items()):
    print(k, "requests %d forced %d length %d" % tuple(v))
print("keys of a request_end:", sorted(next(x for x in ev if x["event"] == "request_end").keys()))

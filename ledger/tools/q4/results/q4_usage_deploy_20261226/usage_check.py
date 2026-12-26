#!/usr/bin/env python3
"""On a running server: the chat usage counts the thinking tokens. usage: usage_check.py <host> <port>"""
import http.client, json, sys
host, port = sys.argv[1], int(sys.argv[2])
bad = 0
for effort, stream in [("high", False), ("high", True), ("none", False)]:
    b = {"messages": [{"role": "user", "content": "What is 17 * 23? Answer with the number."}], "max_tokens": 4000, "temperature": 0, "reasoning_effort": effort, "stream": stream}
    if stream: b["stream_options"] = {"include_usage": True}
    c = http.client.HTTPConnection(host, port, timeout=300)
    c.request("POST", "/v1/chat/completions", json.dumps(b), {"Content-Type": "application/json"})
    r = c.getresponse(); d = r.read().decode(); c.close()
    if stream:
        ev = [json.loads(l[6:]) for l in d.splitlines() if l.startswith("data: {")]
        u = [e["usage"] for e in ev if e.get("usage")][-1]
        text = "".join((x["delta"].get("content") or "") for e in ev for x in e.get("choices", []))
    else:
        j = json.loads(d); u = j["usage"]; text = j["choices"][0]["message"]["content"]
    n = (u.get("completion_tokens_details") or {}).get("reasoning_tokens")
    ok = r.status == 200 and "391" in text and ((n or 0) == 0 if effort == "none" else 0 < (n or 0) < u["completion_tokens"])
    bad += not ok
    print("PASS" if ok else "FAIL", f"effort {effort}, stream {stream}: completion {u['completion_tokens']}, reasoning {n}, answer has 391: {'391' in text}")
sys.exit(bool(bad))

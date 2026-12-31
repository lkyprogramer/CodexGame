#!/usr/bin/env python3
"""What the PRs of 2026-12-31 changed on the wire, on a live server. usage: http_prs2.py <host> <port>"""
import http.client, json, sys
H, P = sys.argv[1], int(sys.argv[2]); bad = 0
def say(ok, what):
    global bad; bad += not ok; print("PASS" if ok else "FAIL", what, flush=True)
def post(path, body):
    c = http.client.HTTPConnection(H, P, timeout=300); c.request("POST", path, json.dumps(body), {"Content-Type": "application/json"}); r = c.getresponse(); return r.status, r.read()
M = "openclaw/Qwen4-35B-A3B"; ask = [{"role": "user", "content": "Call the tool note with text set to 1234."}]
base = {"model": M, "temperature": 0, "max_tokens": 400, "enable_thinking": False}
def tool(p, **root): return [{"type": "function", "function": {"name": "note", "description": "Stores a note.", "parameters": {"type": "object", "properties": {"text": p}, "required": ["text"], **root}}}]
def events(b): return [json.loads(l[6:]) for l in b.decode().split("\n") if l.startswith("data: ") and l != "data: [DONE]"]
# 79: the calls come in a chunk of their own, then the finish
s, b = post("/v1/chat/completions", dict(base, stream=True, messages=ask, tools=tool({"type": "string"}))); ch = [e["choices"][0] for e in events(b) if e.get("choices")] if s == 200 else []
at = [i for i, c in enumerate(ch) if c["delta"].get("tool_calls")]
say(len(at) == 1 and at[0] == len(ch) - 2 and ch[at[0]]["finish_reason"] is None and ch[-1]["delta"] == {} and ch[-1]["finish_reason"] == "tool_calls", "a stream's calls before its finish: %d chunks, calls in %s" % (len(ch), at))
one = ch[at[0]]["delta"]["tool_calls"] if at else []; s, b = post("/v1/chat/completions", dict(base, messages=ask, tools=tool({"type": "string"}))); two = json.loads(b)["choices"][0]["message"].get("tool_calls") or []
f = lambda t: [(c["function"]["name"], json.loads(c["function"]["arguments"])) for c in t]
say(len(one) == 1 and f(one) == f(two) == [("note", {"text": "1234"})], "the same call as without a stream: %s" % f(one))
# 74, 78: a chain of 20,000 references does not end the server
n = 20000; defs = {str(i): {"$ref": "#/$defs/%d" % (i + 1)} for i in range(n)}; defs[str(n)] = {"type": "string"}
s, b = post("/v1/chat/completions", dict(base, messages=ask, tools=[{**t, "function": {**t["function"], "parameters": {**t["function"]["parameters"], "$defs": {k: defs[k] for k in list(defs)[:64]}}}} for t in tool({"$ref": "#/$defs/0"})]))
say(s == 200, "a short chain of references: %d" % s)
s, b = post("/v1/chat/completions", dict(base, messages=ask, tools=tool({"$ref": "#/$defs/0"}, **{"$defs": defs}))); say(s in (200, 400), "a chain of 20,000 references: %d %s" % (s, b[:120].decode(errors="replace") if s != 200 else ""))
# 86: the parameter at fault, the explicit effort before the switch, a budget where there is none stays ignored
msg = [{"role": "user", "content": "Say hello."}]; b0 = {"model": M, "messages": msg, "max_tokens": 8}
for body, p in [({"enable_thinking": "false"}, "enable_thinking"), ({"preserve_thinking": 1}, "preserve_thinking"), ({"reasoning_effort": "medium"}, "reasoning_effort"), ({"thinking_budget": 0}, "thinking_budget")]:
    s, b = post("/v1/chat/completions", {**b0, **body}); e = json.loads(b).get("error", {}); say(s == 400 and e.get("param") == p, "%s: %d param %s" % (body, s, e.get("param")))
for body in [{"enable_thinking": False, "reasoning_effort": "high"}, {"enable_thinking": True, "reasoning_effort": "none"}]:
    s, b = post("/v1/chat/completions", {**b0, **body}); say(s == 200, "%s: %d" % (body, s))
s, b = post("/v1/completions", {"model": M, "prompt": "Hello", "max_tokens": 4, "thinking_budget": 16}); say(s == 200, "/v1/completions with a budget: %d" % s)
s, b = post("/v1/chat/completions", b0); say(s == 200, "a request after them")
sys.exit(bool(bad))

#!/usr/bin/env python3
"""rules_tn.txt 3: the history calls the command tool by a name the request does not offer ("exec"; the tool is "exec_command"), so the model tends to write it again.
Usage: tn_http.py <host> <port> [record]. record: counts only (an engine without the completion). Else exit code 1 when a line says FAIL."""
import http.client, json, sys, threading, time
H, P = sys.argv[1], int(sys.argv[2]); REC = sys.argv[3:] == ["record"]
MODEL = "openclaw/Qwen4-35B-A3B"; bad = 0
SCHEMA = {"type": "object", "properties": {"cmd": {"type": "string"}, "workdir": {"type": "string"}}, "required": ["cmd"], "additionalProperties": False}
OTHER = {"type": "object", "properties": {"session_id": {"type": "integer"}, "chars": {"type": "string"}}, "required": ["session_id"]}
DOC = "\n".join("note %d: the build of part %d needs %d files and the check of part %d" % (i, i * 7 % 41, i * 13 % 97, i * 5 % 29) for i in range(400))
CMDS = ["ls", "cat README.md", "git status", "ls src", "wc -l src/main.py", "git log --oneline -3"]


def say(ok, text):
    global bad
    bad += not ok
    print(("PASS " if ok else "NOTE " if REC else "FAIL ") + text, flush=True)


def post(path, body):
    c = http.client.HTTPConnection(H, P, timeout=300)
    c.request("POST", path, json.dumps(body), {"Content-Type": "application/json"})
    r = c.getresponse(); raw = r.read(); c.close()
    return r.status, raw


def chat(k, temp, more=()):
    m = [{"role": "system", "content": "You are a coding agent. Use the tools; one call per answer, no prose."}, {"role": "user", "content": DOC + "\n\nLook around the project, job %d." % k}]
    for i, c in enumerate(CMDS):
        m += [{"role": "assistant", "content": "", "tool_calls": [{"id": "c%d" % i, "type": "function", "function": {"name": "exec", "arguments": json.dumps({"cmd": c})}}]},
              {"role": "tool", "tool_call_id": "c%d" % i, "content": "ok %d" % (i + k)}]
    m += [{"role": "user", "content": "Now run: python3 -m pytest -q tests/test_%d.py" % k}, *more]
    tools = [{"type": "function", "function": {"name": n, "description": d, "parameters": s}} for n, d, s in (("exec_command", "Runs a shell command.", SCHEMA), ("write_stdin", "Writes to a running command.", OTHER))]
    b = {"model": MODEL, "messages": m, "tools": tools, "max_tokens": 2000, "enable_thinking": False}
    if temp is not None:
        b["temperature"] = temp
    st, raw = post("/v1/chat/completions", b)
    if st != 200:
        return "status %d" % st, None, raw[:160].decode("utf-8", "replace")
    j = json.loads(raw); msg = j["choices"][0]["message"]; calls = msg.get("tool_calls") or []
    return "ok", [(c["function"]["name"], c["function"]["arguments"]) for c in calls], (msg, j.get("usage") or {})


def resp(k, temp):
    inp = [{"type": "message", "role": "user", "content": [{"type": "input_text", "text": DOC + "\n\nLook around the project, job %d." % k}]}]
    for i, c in enumerate(CMDS):
        inp += [{"type": "function_call", "call_id": "c%d" % i, "name": "exec", "arguments": json.dumps({"cmd": c})}, {"type": "function_call_output", "call_id": "c%d" % i, "output": "ok %d" % (i + k)}]
    inp += [{"type": "message", "role": "user", "content": [{"type": "input_text", "text": "Now run: python3 -m pytest -q tests/test_%d.py" % k}]}]
    tools = [{"type": "function", "name": "exec_command", "description": "Runs a shell command.", "strict": False, "parameters": SCHEMA}, {"type": "function", "name": "write_stdin", "description": "Writes to a running command.", "strict": False, "parameters": OTHER}]
    b = {"model": MODEL, "instructions": "You are a coding agent. Use the tools; one call per answer, no prose.", "input": inp, "tools": tools, "stream": True, "store": False, "reasoning": {"effort": "low"}}
    if temp is not None:
        b["temperature"] = temp
    st, raw = post("/v1/responses", b)
    if st != 200:
        return "status %d" % st, None, raw[:160].decode("utf-8", "replace")
    evs = [json.loads(l[6:]) for l in raw.split(b"\n") if l.startswith(b"data: ") and l.strip() != b"data: [DONE]"]
    last = evs[-1]
    if last["type"] != "response.completed":
        return last["type"], None, str(last["response"].get("error"))[:160]
    return "ok", [(o["name"], o["arguments"]) for o in last["response"]["output"] if o["type"] == "function_call"], None


def fits(calls):
    try:
        return bool(calls) and all(n == "exec_command" and set(json.loads(a)) <= {"cmd", "workdir"} and isinstance(json.loads(a)["cmd"], str) for n, a in calls)
    except (ValueError, KeyError):
        return False


tot = good = 0
for name, f in (("chat", chat), ("responses", resp)):
    for temp in (0, None):
        for at_once in (1, 3):
            out = [None] * 6
            def go(ks):
                for k in ks:
                    out[k] = f(100 * at_once + 10 * (temp is None) + k, temp)
            th = [threading.Thread(target=go, args=(range(i, 6, at_once),)) for i in range(at_once)]
            [t.start() for t in th]; [t.join() for t in th]
            n = sum(o is not None and o[0] == "ok" and fits(o[1]) for o in out); tot += 6; good += n
            say(n == 6, "%s temperature %s, %d at once: %d of 6 call exec_command with fitting arguments %s" % (name, temp, at_once, n, [(o[0], o[1] or o[2]) for o in out if not (o[0] == "ok" and fits(o[1]))][:2]))
s1, a, x = chat(900, 0); s2, b, _ = chat(900, 0)
say(s1 == s2 == "ok" and a == b, "the same greedy request twice: same call")
if s1 == "ok" and a:
    msg, use = x
    s3, _, y = chat(900, 0, [{"role": "assistant", "content": msg.get("content") or "", "tool_calls": msg["tool_calls"]}, {"role": "tool", "tool_call_id": msg["tool_calls"][0]["id"], "content": "3 passed"}, {"role": "user", "content": "Now run: git diff --stat"}])
    got = ((y[1].get("prompt_tokens_details") or {}).get("cached_tokens") or 0) if s3 == "ok" else 0
    say(s3 == "ok" and got >= 0.9 * use["prompt_tokens"], "the follow-up reuses the state: cached %s of the first prompt's %s" % (got, use.get("prompt_tokens")))
print("%d of %d" % (good, tot))
sys.exit(1 if bad and not REC else 0)
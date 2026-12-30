#!/usr/bin/env python3
"""rules_tn.txt 3: the history calls the command tool by a name the request does not offer ("exec"; the tool is "exec_command"), so the model tends to write it again.
Every answer of the matrix is streamed: the calls are put together from the events as a client does, and the name, the call id and the arguments must be the same in every event and in the final result.
Usage: tn_http.py <host> <port> [record]. record: counts only (an engine without the completion). Else exit code 1 when a line says FAIL.
       TN_PUSH=1, 2, 3 (rules_tn3.txt) makes the wrong name likelier: 1 the instructions name the tool "exec", 2 the last request does too, 3 twice as many earlier calls.
       tn_http.py selftest: the stream checks on made-up streams, right ones and ones with a single fault each (CPU only, no server)."""
import copy, http.client, json, os, sys, threading
SELF = sys.argv[1:] == ["selftest"]
H, P = (None, 0) if SELF else (sys.argv[1], int(sys.argv[2])); REC = sys.argv[3:] == ["record"]
MODEL = "openclaw/Qwen4-35B-A3B"; bad = 0
SCHEMA = {"type": "object", "properties": {"cmd": {"type": "string"}, "workdir": {"type": "string"}}, "required": ["cmd"], "additionalProperties": False}
OTHER = {"type": "object", "properties": {"session_id": {"type": "integer"}, "chars": {"type": "string"}}, "required": ["session_id"]}
DOC = "\n".join("note %d: the build of part %d needs %d files and the check of part %d" % (i, i * 7 % 41, i * 13 % 97, i * 5 % 29) for i in range(400))
CMDS = ["ls", "cat README.md", "git status", "ls src", "wc -l src/main.py", "git log --oneline -3"]
PUSH = int(os.environ.get("TN_PUSH", "0"))
if PUSH >= 3:
    CMDS += ["ls tests", "cat setup.cfg", "git diff", "ls docs", "wc -l tests/*.py", "git branch"]
SYS = "You are a coding agent. Use the tools; one call per answer, no prose." + (" Shell commands run through the exec tool." if PUSH >= 1 else "")
ASK = "Now run with the exec tool: " if PUSH >= 2 else "Now run: "


def say(ok, text):
    global bad
    bad += not ok
    print(("PASS " if ok else "NOTE " if REC else "FAIL ") + text, flush=True)


def post(path, body):
    c = http.client.HTTPConnection(H, P, timeout=300)
    c.request("POST", path, json.dumps(body), {"Content-Type": "application/json"})
    r = c.getresponse(); raw = r.read(); c.close()
    return r.status, raw


def sse(raw):
    return [json.loads(l[6:]) for l in raw.split(b"\n") if l.startswith(b"data: ") and l.strip() != b"data: [DONE]"]


def responses_calls(evs):
    """(the calls of the final response as (name, arguments), the faults of the stream)."""
    wrong, items = [], {}
    final = evs[-1]["response"]["output"]
    for e in evs:
        t, i = e["type"], e.get("output_index")
        if t == "response.output_item.added" and e["item"]["type"] == "function_call":
            if i in items:
                wrong.append("item %s added twice" % i)
            items[i] = {"item": e["item"], "delta": e["item"].get("arguments") or "", "args": None, "done": None}
        elif t.startswith("response.function_call_arguments."):
            x = items.get(i)
            if x is None or x["done"] or e["item_id"] != x["item"]["id"]:
                wrong.append("%s for no open call at %s" % (t, i))
            elif t.endswith(".delta"):
                if x["args"] is not None:
                    wrong.append("a delta after the end of the arguments at %s" % i)
                x["delta"] += e["delta"]
            else:
                x["args"] = e["arguments"]
        elif t == "response.output_item.done" and e["item"]["type"] == "function_call":
            if i not in items or items[i]["done"]:
                wrong.append("item %s done but not open" % i)
            else:
                items[i]["done"] = e["item"]
    want = {i: o for i, o in enumerate(final) if o["type"] == "function_call"}
    if set(items) != set(want):
        wrong.append("calls at %s in the events, at %s in the response" % (sorted(items), sorted(want)))
    for i in set(items) & set(want):
        x, o = items[i], want[i]
        done = x["done"] or {}
        for k in ("id", "call_id", "name", "namespace"):
            if not x["item"].get(k) == done.get(k) == o.get(k):
                wrong.append("%s at %d: added %r, done %r, response %r" % (k, i, x["item"].get(k), done.get(k), o.get(k)))
        if not x["delta"] == x["args"] == done.get("arguments") == o["arguments"]:
            wrong.append("arguments at %d: deltas %r, end %r, done %r, response %r" % (i, x["delta"], x["args"], done.get("arguments"), o["arguments"]))
    ids = [o.get("call_id") for o in want.values()]
    if len(set(ids)) != len(ids) or not all(ids):
        wrong.append("call ids %s" % ids)
    return [(o["name"], o["arguments"]) for o in want.values()], wrong


def chat_calls(evs):
    """(the message put together from the chunks, the faults of the stream). Chat sends no final copy: the whole answer to the same greedy request is compared below."""
    wrong, calls, text, finish = [], [], "", None
    for e in evs:
        for ch in e.get("choices") or []:
            d = ch.get("delta") or {}
            text += d.get("content") or ""
            for c in d.get("tool_calls") or []:
                f, i = c.get("function") or {}, c.get("index")
                if finish:
                    wrong.append("a call after the finish")
                if i == len(calls):
                    calls.append({"id": c.get("id"), "type": "function", "function": {"name": f.get("name"), "arguments": f.get("arguments") or ""}})
                elif isinstance(i, int) and 0 <= i < len(calls):
                    x = calls[i]
                    if c.get("id") not in (None, x["id"]) or f.get("name") not in (None, x["function"]["name"]):
                        wrong.append("call %d goes on as %r %r" % (i, c.get("id"), f.get("name")))
                    x["function"]["arguments"] += f.get("arguments") or ""
                else:
                    wrong.append("call index %r after %d calls" % (i, len(calls)))
            finish = ch.get("finish_reason") or finish
    ids, names = [c["id"] for c in calls], [c["function"]["name"] for c in calls]
    if len(set(ids)) != len(ids) or not all(ids) or not all(names):
        wrong.append("call ids %s, names %s" % (ids, names))
    if finish != ("tool_calls" if calls else "stop"):
        wrong.append("finish %s with %d calls" % (finish, len(calls)))
    return {"content": text, "tool_calls": calls}, wrong


def selftest():
    a1, a2 = json.dumps({"cmd": "printf \"a\\tb\"\nls"}), json.dumps({"chars": "停", "session_id": 1}, ensure_ascii=False)
    evs, out = [], [{"type": "reasoning", "id": "rs"}]
    for i, (n, a) in enumerate((("exec_command", a1), ("write_stdin", a2)), 1):
        it = {"type": "function_call", "id": "fc%d" % i, "call_id": "call%d" % i, "name": n, "arguments": "", "status": "in_progress"}
        full = dict(it, arguments=a, status="completed")
        out.append(full)
        evs.append({"type": "response.output_item.added", "output_index": i, "item": it})
        evs += [{"type": "response.function_call_arguments.delta", "output_index": i, "item_id": it["id"], "delta": a[j:j + 7]} for j in range(0, len(a), 7)]
        evs += [{"type": "response.function_call_arguments.done", "output_index": i, "item_id": it["id"], "arguments": a}, {"type": "response.output_item.done", "output_index": i, "item": full}]
    evs = json.loads(json.dumps(evs + [{"type": "response.completed", "response": {"output": out}}]))
    at = lambda t, n=0: [i for i, e in enumerate(evs) if e["type"].endswith(t)][n]
    add, dl, end, dn = at("item.added"), at(".delta", 1), at("arguments.done"), at("item.done")

    def put(*path, to):
        def f(x):
            for p in path[:-1]:
                x = x[p]
            x[path[-1]] = to
        return f

    def one_id(x):
        for o in [e["item"] for e in x if "item" in e] + x[-1]["response"]["output"][1:]:
            o["call_id"] = "call1"

    last = (-1, "response", "output", 1)
    faults = {
        "the name in the first event": put(add, "item", "name", to="exec"), "the name in the last event": put(dn, "item", "name", to="exec"), "the name in the response": put(*last, "name", to="exec"),
        "the call id in the first event": put(add, "item", "call_id", to="x"), "the call id in the last event": put(dn, "item", "call_id", to="x"), "the call id in the response": put(*last, "call_id", to="x"),
        "one call id for both": one_id, "a delta changed": put(dl, "delta", to="zzz"), "a delta lost": lambda x: x.pop(dl), "a delta twice": lambda x: x.insert(dl, copy.deepcopy(x[dl])),
        "a delta of another item": put(dl, "item_id", to="fc2"), "a delta after the end": lambda x: x.insert(end, x.pop(end - 1)), "the arguments at their end": put(end, "arguments", to="{}"),
        "the arguments in the last event": put(dn, "item", "arguments", to="{}"), "the arguments in the response": put(*last, "arguments", to="{}"), "no first event": lambda x: x.pop(add),
        "no end of the arguments": lambda x: x.pop(end), "no last event": lambda x: x.pop(dn), "a call missing in the response": lambda x: x[-1]["response"]["output"].pop(),
    }
    calls, wrong = responses_calls(evs)
    say(calls == [("exec_command", a1), ("write_stdin", a2)] and not wrong, "responses: a right stream, arguments in pieces %s" % wrong)
    for name, f in faults.items():
        x = copy.deepcopy(evs)
        f(x)
        say(x != evs and bool(responses_calls(x)[1]), "responses, a fault is seen: %s" % name)

    def part(i, args, cid=None, name=None):
        c = {"index": i, "function": {"arguments": args}}
        if cid:
            c["id"], c["function"]["name"] = cid, name
        return {"choices": [{"delta": {"tool_calls": [c]}, "finish_reason": None}]}

    ch = [part(0, a1[:5], "c1", "exec_command"), part(0, a1[5:]), part(1, a2[:9], "c2", "write_stdin"), part(1, a2[9:]), {"choices": [{"delta": {}, "finish_reason": "tool_calls"}]}, {"choices": [], "usage": {}}]
    tc = lambda x, i: x[i]["choices"][0]["delta"]["tool_calls"][0]
    msg, wrong = chat_calls(ch)
    say([(c["id"], c["function"]["name"], c["function"]["arguments"]) for c in msg["tool_calls"]] == [("c1", "exec_command", a1), ("c2", "write_stdin", a2)] and not wrong, "chat: a right stream, arguments in pieces %s" % wrong)
    for name, f in {
        "another id later": lambda x: tc(x, 1).update(id="c9"), "another name later": lambda x: tc(x, 1)["function"].update(name="exec"), "one id for both": lambda x: tc(x, 2).update(id="c1"),
        "no id": lambda x: tc(x, 0).pop("id"), "no name": lambda x: tc(x, 0)["function"].pop("name"), "an index left out": lambda x: [tc(x, i).update(index=2) for i in (2, 3)],
        "the wrong finish": lambda x: x[4]["choices"][0].update(finish_reason="stop"), "a call after the finish": lambda x: x.insert(3, x.pop(4)),
    }.items():
        x = copy.deepcopy(ch)
        f(x)
        say(x != ch and bool(chat_calls(x)[1]), "chat, a fault is seen: %s" % name)
    sys.exit(1 if bad else 0)


def chat(k, temp, more=(), stream=True):
    m = [{"role": "system", "content": SYS}, {"role": "user", "content": DOC + "\n\nLook around the project, job %d." % k}]
    for i, c in enumerate(CMDS):
        m += [{"role": "assistant", "content": "", "tool_calls": [{"id": "c%d" % i, "type": "function", "function": {"name": "exec", "arguments": json.dumps({"cmd": c})}}]},
              {"role": "tool", "tool_call_id": "c%d" % i, "content": "ok %d" % (i + k)}]
    m += [{"role": "user", "content": ASK + "python3 -m pytest -q tests/test_%d.py" % k}, *more]
    tools = [{"type": "function", "function": {"name": n, "description": d, "parameters": s}} for n, d, s in (("exec_command", "Runs a shell command.", SCHEMA), ("write_stdin", "Writes to a running command.", OTHER))]
    b = {"model": MODEL, "messages": m, "tools": tools, "max_tokens": 2000, "enable_thinking": False, "stream": stream}
    if stream:
        b["stream_options"] = {"include_usage": True}
    if temp is not None:
        b["temperature"] = temp
    st, raw = post("/v1/chat/completions", b)
    if st != 200:
        return "status %d" % st, None, raw[:160].decode("utf-8", "replace")
    if stream:
        evs = sse(raw)
        if "error" in evs[-1]:
            return "error", None, str(evs[-1]["error"])[:400]
        msg, wrong = chat_calls(evs); use = next((e["usage"] for e in reversed(evs) if e.get("usage")), {})
    else:
        j = json.loads(raw); msg, wrong, use = j["choices"][0]["message"], [], j.get("usage") or {}
    return "stream differs" if wrong else "ok", [(c["function"]["name"], c["function"]["arguments"]) for c in msg.get("tool_calls") or []], wrong or (msg, use)


def resp(k, temp):
    inp = [{"type": "message", "role": "user", "content": [{"type": "input_text", "text": DOC + "\n\nLook around the project, job %d." % k}]}]
    for i, c in enumerate(CMDS):
        inp += [{"type": "function_call", "call_id": "c%d" % i, "name": "exec", "arguments": json.dumps({"cmd": c})}, {"type": "function_call_output", "call_id": "c%d" % i, "output": "ok %d" % (i + k)}]
    inp += [{"type": "message", "role": "user", "content": [{"type": "input_text", "text": ASK + "python3 -m pytest -q tests/test_%d.py" % k}]}]
    tools = [{"type": "function", "name": "exec_command", "description": "Runs a shell command.", "strict": False, "parameters": SCHEMA}, {"type": "function", "name": "write_stdin", "description": "Writes to a running command.", "strict": False, "parameters": OTHER}]
    b = {"model": MODEL, "instructions": SYS, "input": inp, "tools": tools, "stream": True, "store": False, "reasoning": {"effort": "low"}}
    if temp is not None:
        b["temperature"] = temp
    st, raw = post("/v1/responses", b)
    if st != 200:
        return "status %d" % st, None, raw[:160].decode("utf-8", "replace")
    evs = sse(raw)
    last = evs[-1]
    if last["type"] != "response.completed":
        return last["type"], None, str(last["response"].get("error"))[:400]
    calls, wrong = responses_calls(evs)
    return "stream differs" if wrong else "ok", calls, wrong


def fits(calls):
    try:
        return bool(calls) and all(n == "exec_command" and set(json.loads(a)) <= {"cmd", "workdir"} and isinstance(json.loads(a)["cmd"], str) for n, a in calls)
    except (ValueError, KeyError):
        return False


if SELF:
    selftest()
tot = good = named = 0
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
            named += sum(o is not None and o[0] != "ok" and 'calls "exec"' in str(o[2]) for o in out)
            say(n == 6, "%s temperature %s, %d at once: %d of 6 call exec_command with fitting arguments %s" % (name, temp, at_once, n, [(o[0], o[1] if o[0] == "ok" else o[2]) if o else "no answer" for o in out if not (o and o[0] == "ok" and fits(o[1]))][:2]))
s1, a, x = chat(900, 0); s2, b, _ = chat(900, 0, stream=False)
say(s1 == s2 == "ok" and bool(a) and a == b, "the same greedy request, streamed and whole: same call")
if s1 == "ok" and a:
    msg, use = x
    s3, _, y = chat(900, 0, [{"role": "assistant", "content": msg.get("content") or "", "tool_calls": msg["tool_calls"]}, {"role": "tool", "tool_call_id": msg["tool_calls"][0]["id"], "content": "3 passed"}, {"role": "user", "content": "Now run: git diff --stat"}])
    got = ((y[1].get("prompt_tokens_details") or {}).get("cached_tokens") or 0) if s3 == "ok" else 0
    say(s3 == "ok" and got >= 0.9 * use["prompt_tokens"], "the follow-up reuses the state: cached %s of the first prompt's %s" % (got, use.get("prompt_tokens")))
print("refused for the name exec: %d" % named)
print("%d of %d" % (good, tot))
sys.exit(1 if bad and not REC else 0)

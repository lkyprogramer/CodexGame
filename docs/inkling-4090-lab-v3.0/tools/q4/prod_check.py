"""Production check of the Qwen4 switch (2026-12-13): the client surface through nginx (127.0.0.1:28343, API key read from the nginx
config, never printed). usage: prod_check.py <out.json>"""
import json, re, sys, threading, time, urllib.request, urllib.error
conf = open("/etc/nginx/conf.d/openclaw-28343.conf").read()
KEY = re.search(r'"Bearer ([^"]+)" 1;', conf).group(1)
U = "http://127.0.0.1:28343"
res = {}
def req(path, body=None, key=True, stream=False, timeout=600):
    h = {"Content-Type": "application/json"}
    if key: h["Authorization"] = "Bearer " + KEY
    r = urllib.request.Request(U + path, data=None if body is None else json.dumps(body).encode(), headers=h, method="POST" if body is not None else "GET")
    t0 = time.time()
    try:
        with urllib.request.urlopen(r, timeout=timeout) as f:
            if stream:
                chunks, first = [], None
                for line in f:
                    line = line.decode().strip()
                    if line.startswith("data: "):
                        if first is None: first = time.time() - t0
                        chunks.append(line[6:])
                return f.status, chunks, first, time.time() - t0
            return f.status, json.loads(f.read()), None, time.time() - t0
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()[:200], None, time.time() - t0
def chk(name, ok, **kw):
    res[name] = dict(ok=bool(ok), **kw); print(("PASS " if ok else "FAIL ") + name, json.dumps(kw, ensure_ascii=False)[:300], flush=True)
s, b, _, _ = req("/v1/models", key=False); chk("auth_required", s == 401, status=s)
s, b, _, _ = req("/v1/models"); chk("models", s == 200 and b["data"][0]["id"] == "openclaw/Qwen4-35B-A3B", status=s, ids=[d["id"] for d in b["data"]] if s == 200 else b)
OLD = "openclaw/Qwen3.8-next"
s, b, _, t = req("/v1/chat/completions", {"model": OLD, "messages": [{"role": "user", "content": "用一句话说明：TCP 和 UDP 的主要区别是什么？"}], "max_tokens": 300})
c = b["choices"][0]["message"].get("content", "") if s == 200 else ""
chk("chat_old_model_id", s == 200 and len(c.strip()) > 5 and b["choices"][0]["finish_reason"] == "stop", status=s, content=c[:160], secs=round(t, 2), usage=b.get("usage") if s == 200 else b)
s, ch, first, t = req("/v1/chat/completions", {"model": OLD, "stream": True, "messages": [{"role": "user", "content": "Count from 1 to 10, separated by spaces."}], "max_tokens": 100}, stream=True)
txt = "".join((json.loads(x)["choices"][0].get("delta", {}).get("content") or "") for x in ch if x != "[DONE]" and json.loads(x).get("choices"))
chk("stream", s == 200 and ch and ch[-1] == "[DONE]" and "1 2 3" in txt and "10" in txt, status=s, chunks=len(ch), ttfb=round(first or -1, 3), secs=round(t, 2), text=txt[:80])
tools = [{"type": "function", "function": {"name": "get_weather", "description": "Get the current weather for a city", "parameters": {"type": "object", "properties": {"city": {"type": "string"}, "unit": {"type": "string", "enum": ["c", "f"]}}, "required": ["city"]}}}]
msgs = [{"role": "user", "content": "What's the weather in Hangzhou right now, in celsius? Use the tool."}]
s, b, _, t = req("/v1/chat/completions", {"model": OLD, "messages": msgs, "tools": tools, "max_tokens": 1024})
m = b["choices"][0]["message"] if s == 200 else {}
calls = m.get("tool_calls") or []
args = json.loads(calls[0]["function"]["arguments"]) if calls else {}
chk("tool_call", s == 200 and b["choices"][0]["finish_reason"] == "tool_calls" and calls and calls[0]["function"]["name"] == "get_weather" and "hangzhou" in str(args.get("city", "")).lower(), status=s, args=args, secs=round(t, 2))
if calls:
    msgs2 = msgs + [{"role": "assistant", "content": m.get("content") or "", "tool_calls": calls}, {"role": "tool", "tool_call_id": calls[0]["id"], "content": json.dumps({"city": "Hangzhou", "temp_c": 17, "sky": "light rain"})}]
    s, b, _, t = req("/v1/chat/completions", {"model": OLD, "messages": msgs2, "tools": tools, "max_tokens": 1024})
    c = b["choices"][0]["message"].get("content", "") if s == 200 else ""
    chk("tool_result_answer", s == 200 and "17" in c and b["choices"][0]["finish_reason"] == "stop", status=s, content=c[:160], secs=round(t, 2))
s, b, _, t = req("/v1/chat/completions", {"model": OLD, "messages": [{"role": "user", "content": "A train leaves at 09:40 and arrives at 13:15. How many minutes is the trip? Answer with the number only."}], "reasoning_effort": "high", "max_tokens": 4096})
m = b["choices"][0]["message"] if s == 200 else {}
chk("thinking", s == 200 and (m.get("reasoning_content") or "").strip() and "215" in (m.get("content") or ""), status=s, reasoning_chars=len(m.get("reasoning_content") or ""), content=(m.get("content") or "")[:60], secs=round(t, 2), usage=b.get("usage") if s == 200 else b)
hist = [{"role": "user", "content": "记住这个代号：蓝鲸-42。只回复“好的”。"}]
s, b, _, t1 = req("/v1/chat/completions", {"model": OLD, "messages": hist, "max_tokens": 50})
hist += [{"role": "assistant", "content": b["choices"][0]["message"].get("content", "") if s == 200 else ""}, {"role": "user", "content": "刚才的代号是什么？只回复代号。"}]
s2, b2, _, t2 = req("/v1/chat/completions", {"model": OLD, "messages": hist, "max_tokens": 50})
c2 = b2["choices"][0]["message"].get("content", "") if s2 == 200 else ""
chk("multi_turn", s == 200 and s2 == 200 and "42" in c2, content=c2[:60], secs=[round(t1, 2), round(t2, 2)])
s, b, _, _ = req("/v1/chat/completions", {"model": OLD, "messages": [{"role": "user", "content": "hi"}], "max_tokens": 10 ** 7})
chk("too_large_max_tokens_is_4xx", 400 <= s < 500, status=s, body=str(b)[:120])
out = [None, None]
def one(i):
    out[i] = req("/v1/chat/completions", {"model": OLD, "messages": [{"role": "user", "content": "Write two sentences about the sea. Variant %d." % i}], "max_tokens": 120})
th = [threading.Thread(target=one, args=(i,)) for i in (0, 1)]
[x.start() for x in th]; [x.join() for x in th]
chk("concurrent_two", all(o and o[0] == 200 and o[1]["choices"][0]["message"].get("content") for o in out), secs=[round(o[3], 2) for o in out if o])
s, b, _, _ = req("/metrics")
chk("metrics_endpoint_info_only", True, status=s, note="serve-qwen4 has no /metrics; nginx forwards it (expected 404 from the engine)")
json.dump(res, open(sys.argv[1], "w"), ensure_ascii=False, indent=1)
print("SUMMARY", sum(v["ok"] for v in res.values()), "/", len(res))

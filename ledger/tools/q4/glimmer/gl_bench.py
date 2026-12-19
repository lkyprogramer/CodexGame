"""v3.0.482 G2: checks and speed sweeps of Glimmer on llama-server. usage: gl_bench.py <checks|sweep|depth|prefill|crash|long> <out.jsonl> [k=v ...]"""
import glob, http.client, json, random, sys, time
PORT, OUT = 18346, open(sys.argv[2], "a")
SRC = {p.split("/")[-1]: open(p, errors="replace").read() for p in sorted(glob.glob("/usr/lib/python3.11/*.py"))}
ALL = "\n\n".join("# file: %s\n%s" % kv for kv in SRC.items())
def post(path, body, timeout=1800):
    c = http.client.HTTPConnection("127.0.0.1", PORT, timeout=timeout); c.request("POST", path, json.dumps(body), {"Content-Type": "application/json"}); r = c.getresponse(); return r.status, json.loads(r.read())
def emit(**k):
    OUT.write(json.dumps(k, ensure_ascii=False) + "\n"); OUT.flush()
def chat(messages, n=600, seed=1, effort="high", **kw):
    t = time.time(); st, x = post("/v1/chat/completions", {"messages": messages, "max_tokens": n, "seed": seed, "reasoning_effort": effort, **kw})
    return st, x, time.time() - t
def tim(x): 
    t = x.get("timings", {}); return {k: t.get(k) for k in ("cache_n", "prompt_n", "prompt_ms", "prompt_per_second", "predicted_n", "predicted_ms", "predicted_per_second", "draft_n", "draft_n_accepted")}
def ntok(s): return len(post("/tokenize", {"content": s})[1]["tokens"])
def filler(tokens, start=0):
    s = ALL[start:start + int(tokens * 4.4)]; n = ntok(s); return s[:int(len(s) * tokens / n)]
def prompts(depth=0):
    f = filler(depth) + "\n\n" if depth else ""
    return [("rewrite", f + "Here is textwrap.py:\n" + SRC["textwrap.py"][:14000] + "\n\nAdd type hints to every function signature and show the complete new file."),
            ("write", f + "Write a Java class StockReservationService for Spring Boot: reserve, confirm and release stock with optimistic locking, idempotent by request id, with retries and clear exceptions. Show the complete code with the entity and the repository."),
            ("think", f + "A payment callback and a timeout job can both close the same order. Find every interleaving that leaves stock released but the order paid, given: read order, check status, update order by id, update stock by id, in one transaction at READ COMMITTED on MySQL. Then give the smallest fix in SQL.")]
def run(name, depth=0, seeds=(1, 2), n=600, **kw):
    for pn, p in prompts(depth):
        chat([{"role": "user", "content": p}], 1, 1, **kw)  # the prompt is in the cache for the timed calls
        for s in seeds:
            st, x, w = chat([{"role": "user", "content": p}], n, s, **kw); emit(kind="speed", cfg=name, prompt=pn, depth=depth, seed=s, status=st, wall=w, **tim(x))
def checks():
    for e in ("low", "medium", "high", "xhigh", "minimal", "off", "none", "max"):
        st, x, w = chat([{"role": "user", "content": "What is 17*23? Number only."}], 2000, effort=e)
        m = x["choices"][0]["message"] if st == 200 else {}; emit(kind="effort", effort=e, status=st, answer=m.get("content"), think=len(m.get("reasoning_content") or ""), err=str(x.get("error", ""))[:200])
    tool = [{"type": "function", "function": {"name": "write_file", "description": "Write a file", "parameters": {"type": "object", "properties": {"path": {"type": "string"}, "content": {"type": "string"}, "meta": {"type": "object", "properties": {"tags": {"type": "array", "items": {"type": "string"}}, "limits": {"type": "object", "properties": {"max": {"type": "integer"}, "ratio": {"type": "number"}, "strict": {"type": "boolean"}}}}}}, "required": ["path", "content", "meta"]}}}]
    want = {"path": "src/订单/Say \"hi\".java", "content": "class A {\n\tString s = \"a\\n\\\"引号\\\" & <b>\";\n  // 'x' <| y |> ${z}\n}\n", "meta": {"tags": ["支付", "a\"b", "c,d"], "limits": {"max": 100, "ratio": 0.5, "strict": True}}}
    ok = 0
    for s in range(1, 7):
        msg = [{"role": "user", "content": "Call write_file once with exactly these arguments (this is JSON; pass the decoded values):\n" + json.dumps(want, ensure_ascii=False, indent=1)}]
        st, x, w = chat(msg, 6000, s, "low", tools=tool); m = x["choices"][0]["message"] if st == 200 else {}; tc = m.get("tool_calls") or []
        got = json.loads(tc[0]["function"]["arguments"]) if tc else None; diff = [k for k in want if (got or {}).get(k) != want[k]]
        r = {}
        if tc: st2, x2, _ = chat(msg + [m, {"role": "tool", "tool_call_id": tc[0]["id"], "content": "ok"}], 400, s, "low", tools=tool); r = {"next_status": st2, **tim(x2)}
        emit(kind="toolargs", seed=s, status=st, calls=len(tc), differs=diff, got={k: got.get(k) for k in diff} if got else None, **r)
    # a tool loop on a 40K prefix: reuse with and without the past reasoning sent back
    rt = [{"type": "function", "function": {"name": "read_file", "description": "Read a file of the project", "parameters": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}}}]
    for keep in (True, False):
        msg = [{"role": "system", "content": "You are a coding agent. " + filler(40000, 1000 if keep else 200000)}, {"role": "user", "content": "Read a.py, b.py, c.py and d.py one after another, one call per turn, thinking briefly between them. Then summarize."}]
        for i in range(6):
            st, x, w = chat(msg, 3000, 1, "high", tools=rt); m = x["choices"][0]["message"] if st == 200 else {}; emit(kind="reuse", keep_reasoning=keep, turn=i, status=st, wall=w, finish=x["choices"][0]["finish_reason"] if st == 200 else str(x)[:200], think=len(m.get("reasoning_content") or ""), **tim(x))
            if not m.get("tool_calls"): break
            if not keep: m.pop("reasoning_content", None)
            msg.append(m); msg += [{"role": "tool", "tool_call_id": c["id"], "content": SRC["bisect.py"][:3000 + 300 * i]} for c in m["tool_calls"]]
def alive():
    try: return post("/tokenize", {"content": "x"}, 20)[0] == 200
    except OSError: return False
def crash():
    r = random.Random(1); b64 = "".join(r.choice("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/") for _ in range(200000))
    for nm, s in (("letters", "a" * 200000), ("digits", "7" * 200000), ("han", "订" * 200000), ("punct", "=" * 200000), ("spaces", " " * 200000), ("base64", b64)):
        for n in (30000, 200000):
            t = time.time()
            try: st, x = post("/tokenize", {"content": s[:n]}, 120); res = len(x.get("tokens", []))
            except OSError as e: st, res = 0, type(e).__name__
            time.sleep(0.5); a = alive(); emit(kind="crash", text=nm, chars=n, status=st, tokens=res, ms=(time.time() - t - 0.5) * 1e3, alive=a)
            if not a: return
def prefill(name):
    for d in (8000, 32000, 128000):
        for s in ((1,) if d > 100000 else (1, 2)): st, x, w = chat([{"role": "user", "content": "run %s %d\n" % (name, s) + filler(d, 5000 * s) + "\nSay ok."}], 1, s); emit(kind="prefill", cfg=name, depth=d, status=st, **tim(x))
def long():
    st, x, w = chat([{"role": "user", "content": filler(195000) + "\n\nWhich file above defines TextWrapper? Then write a 300 line summary of the first file."}], 1500, 1); emit(kind="long", status=st, wall=w, err=str(x.get("error", ""))[:300], **tim(x))
kw = dict(a.split("=", 1) for a in sys.argv[3:]); mode = sys.argv[1]
spec = {"speculative." + k: (float if k == "p_min" else int)(v) for k, v in kw.items() if k in ("n_max", "p_min")}
name = kw.get("name", "") + "".join(" %s=%s" % i for i in kw.items() if i[0] in ("n_max", "p_min"))
if mode == "checks": checks()
elif mode == "crash": crash()
elif mode == "prefill": prefill(name)
elif mode == "long": long()
elif mode == "best":  # the fastest draft setting of the server-flag sweep
    t = {}
    for l in open(sys.argv[2]):
        r = json.loads(l)
        if r["kind"] == "speed" and r["cfg"].startswith("S "): a = t.setdefault(r["cfg"], [0, 0]); a[0] += r["predicted_n"]; a[1] += r["predicted_ms"]
    print(max(t, key=lambda k: t[k][0] / t[k][1])[2:])
elif mode == "speed": run(name, int(kw.get("depth", 0)), **spec)

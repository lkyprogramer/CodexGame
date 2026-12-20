#!/usr/bin/env python3
"""v3.0.484: the same speed test for every engine, timed at the client from the stream.
usage: speed.py <port> <out.jsonl> <label> [decode] [prefill] [cliff] [--depths 0,32000,128000] [--model id] [--n 600]
decode: 3 prompts x 2 seeds behind a cached prefix; prefill: prompts never seen before, 1 token out; cliff: one fixed ending behind more and more earlier text.
Text sizes are in characters (the tokenizers differ); every line reports the engine's own token counts."""
import glob, http.client, json, os, sys, time
port, out, label = int(sys.argv[1]), open(sys.argv[2], "a"), sys.argv[3]; arg = lambda k, d: sys.argv[sys.argv.index(k) + 1] if k in sys.argv else d
MODEL = arg("--model", "x"); N = int(arg("--n", "600")); SRC = {p.split("/")[-1]: open(p, errors="replace").read() for p in sorted(glob.glob("/usr/lib/python3.11/*.py"))}; ALL = "\n\n".join("# file: %s\n%s" % kv for kv in SRC.items()); CPT = 4.0
def call(content, n, seed, effort="xhigh"):
    b = {"model": MODEL, "messages": [{"role": "user", "content": content}], "max_tokens": n, "seed": seed, "reasoning_effort": effort, "stream": True, "stream_options": {"include_usage": True}}
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=1800); t0 = time.perf_counter(); c.request("POST", "/v1/chat/completions", json.dumps(b), {"Content-Type": "application/json"}); r = c.getresponse()
    if r.status != 200: return {"status": r.status, "err": r.read()[:300].decode("utf-8", "replace")}
    first = last = None; u = {}; tm = None
    for l in r:
        if not l.startswith(b"data: ") or l.strip() == b"data: [DONE]": continue
        d = json.loads(l[6:]); t = time.perf_counter(); u = d.get("usage") or u; tm = d.get("timings") or tm
        for ch in d.get("choices") or []:
            x = ch.get("delta") or {}
            if x.get("content") or x.get("reasoning_content") or x.get("reasoning"): first = first or t; last = t
    end = time.perf_counter(); g = u.get("completion_tokens") or 0; first = first or end; last = last or end
    return {"status": 200, "prompt": u.get("prompt_tokens"), "cached": (u.get("prompt_tokens_details") or {}).get("cached_tokens"), "gen": g, "ttft": round(first - t0, 4), "wall": round(end - t0, 4), "decode_tps": round((g - 1) / (last - first), 2) if g > 1 and last > first else None, "engine": {k: tm.get(k) for k in ("cache_n", "prompt_n", "prompt_ms", "predicted_n", "predicted_ms", "draft_n", "draft_n_accepted")} if tm else None}
def emit(**k): out.write(json.dumps({"label": label, **k}) + "\n"); out.flush()
nonce = "run %d %s\n" % (time.time_ns(), label); text = lambda tok, start=0: ALL[start:start + int(tok * CPT)]
P = [("rewrite", "Here is textwrap.py:\n" + SRC["textwrap.py"][:14000] + "\n\nAdd type hints to every function signature and show the complete new file."),
     ("write", "Write a Java class StockReservationService for Spring Boot: reserve, confirm and release stock with optimistic locking, idempotent by request id, with retries and clear exceptions. Show the complete code with the entity and the repository."),
     ("think", "A payment callback and a timeout job can both close the same order. Find every interleaving that leaves stock released but the order paid, given: read order, check status, update order by id, update stock by id, in one transaction at READ COMMITTED on MySQL. Then give the smallest fix in SQL.")]
call("warm up " + nonce, 64, 1)
if "prefill" in sys.argv:
    for tok in (8000, 32000, 100000):
        for s in (1, 2): emit(kind="prefill", size=tok, **call(nonce + str(s) + text(tok, 400000 * s) + "\nSay ok.", 1, 1))
if "decode" in sys.argv:
    for d in map(int, arg("--depths", "0,32000,128000").split(",")):
        pre = nonce + text(d) + "\n\n" if d else ""
        for name, p in P:
            call(pre + p, 1, 1)
            for s in (1, 2): emit(kind="decode", depth=d, prompt_name=name, seed=s, **call(pre + p, N, s))
if "cliff" in sys.argv:
    tail = SRC["textwrap.py"][2000:6500] + "\n\nRewrite the code above with type hints and docstrings."
    for extra in (0, 1500, 3000, 8000, 30000):
        for s in (1, 2): emit(kind="cliff", extra=extra, seed=s, **call(text(extra, 900000) + "\n\n" + tail, 400, s, "low"))

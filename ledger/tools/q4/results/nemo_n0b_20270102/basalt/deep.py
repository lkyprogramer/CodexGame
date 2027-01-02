import http.client, json, sys, time, glob, os
# deep.py PORT OUT LLAMA_DIR REPS DEPTH...   greedy, 512 tokens, streamed; public source text
port, out, src, reps = int(sys.argv[1]), sys.argv[2], sys.argv[3], int(sys.argv[4])
text = "".join(open(p, errors="replace").read() for p in sorted(glob.glob(src + "/src/*.cpp") + glob.glob(src + "/src/models/*.cpp") + glob.glob(src + "/ggml/src/*.c*")))
def ask(body):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=1800); t0 = time.time()
    c.request("POST", "/v1/chat/completions", json.dumps(body), {"Content-Type": "application/json"}); r = c.getresponse()
    if r.status != 200: return {"error": r.read().decode()[:300], "status": r.status}
    first = last = None; use = None; n = 0
    for line in r:
        if not line.startswith(b"data: ") or line.strip() == b"data: [DONE]": continue
        d = json.loads(line[6:]); use = d.get("usage") or use
        for ch in d.get("choices", []):
            x = ch.get("delta", {})
            if x.get("content") or x.get("reasoning_content") or x.get("reasoning"):
                last = time.time(); first = first or last; n += 1
    return {"ttft": first and first - t0, "write_s": first and last - first, "chunks": n, "usage": use}
name = json.loads((lambda c: (c.request("GET", "/v1/models"), c.getresponse().read())[1])(http.client.HTTPConnection("127.0.0.1", port, timeout=60)))["data"][0]["id"]
cpt = 3.0
with open(out, "a") as f:
    for depth in map(int, sys.argv[5:]):
        for rep in range(reps):
            body = {"model": name, "stream": True, "stream_options": {"include_usage": True}, "temperature": 0, "max_tokens": 512, "reasoning_effort": "low",
                    "messages": [{"role": "user", "content": "run %d-%d %s\n" % (depth, rep, os.urandom(4).hex()) + text[:int(depth * cpt)] + "\n\nExplain in detail what the last function above does and then rewrite it with comments."}]}
            r = ask(body); u = r.get("usage") or {}
            if u.get("prompt_tokens"):
                cpt = int(depth * cpt) / u["prompt_tokens"] * 0.995
                r["write_tps"] = (u["completion_tokens"] - 1) / r["write_s"] if r.get("write_s") else None
            f.write(json.dumps({"depth": depth, "rep": rep, **r}) + "\n"); f.flush(); print(depth, rep, r, flush=True)

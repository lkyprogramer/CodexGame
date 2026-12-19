"""v3.0.481: time to the first generated delta, direct (18345) against the gateway (18343), ABBA order, identical requests; then replies compared."""
import http.client, json, re, statistics as s, time
def call(port, text, n=4, path="/v1/chat/completions", stream=True, **kw):
    q = {"model": "openclaw/Qwen4-35B-A3B", "stream": stream, "temperature": 0, **kw}
    q.update({"max_output_tokens": n, "input": text} if path.endswith("responses") else {"max_tokens": n, "messages": [{"role": "user", "content": text}]})
    b = json.dumps(q)
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=120); t = time.perf_counter(); first = None
    c.request("POST", path, b, {"Content-Type": "application/json"}); r = c.getresponse(); out = b""
    for line in r:
        out += line
        if first is None and re.search(rb'"(reasoning_content|content|delta)":\s*"[^"]', line): first = (time.perf_counter() - t) * 1e3
    return first, out, r.status
q = lambda x: s.quantiles(x, n=20)[18]
for name, text in (("short", "Say hello. "), ("400 KB", "Read this and say hello. " + "signal engine harbor lantern copper meadow " * 9500)):
    for _ in range(3): call(18345, text); call(18343, text)
    d, g = [], []
    for i in range(80):
        for p in ((18345, 18343) if i % 2 == 0 else (18343, 18345)):
            f, _, st = call(p, text); assert st == 200 and f, (st, f)
            (d if p == 18345 else g).append(f)
    print("%s: first delta ms, 80 each, ABBA: direct p50 %.2f p95 %.2f | gateway p50 %.2f p95 %.2f | p95 diff %+.2f, median of pair diffs %+.2f" % (name, s.median(d), q(d), s.median(g), q(g), q(g) - q(d), s.median(b - a for a, b in zip(d, g))))
def norm(b): return re.sub(rb'"(id|created|created_at|completed_at|item_id|call_id|[a-z_]*_ms|[a-z_]*per_second|timings)":\s*("[^"]*"|[0-9.]+|\{[^}]*\})', b"", b)
for path in ("/v1/chat/completions", "/v1/responses"):
    for stream in (True, False):
        a = [norm(call(p, "List five prime numbers and explain 用中文 briefly.", 200, path, stream)[1]) for p in (18345, 18343, 18345)]
        print(path, "stream" if stream else "plain", "direct==gateway", a[0] == a[1], "direct==direct", a[0] == a[2], len(a[0]))

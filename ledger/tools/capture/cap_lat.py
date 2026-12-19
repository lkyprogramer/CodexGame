import http.client, json, statistics as s, time
def one(port, i):
    b = json.dumps({"model": "openclaw/Qwen4-35B-A3B", "stream": True, "max_tokens": 4, "temperature": 0, "messages": [{"role": "user", "content": "word " * 3000 + str(i // 2)}]})
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=60); t = time.perf_counter()
    c.request("POST", "/v1/chat/completions", b, {"Content-Type": "application/json"}); r = c.getresponse(); r.readline(); t1 = time.perf_counter(); r.read(); return (t1 - t) * 1e3
for i in range(4): one(18345, i)
d, g = [], []
for i in range(120): (d if i % 2 == 0 else g).append(one(18345 if i % 2 == 0 else 18344, 10 + (i // 4) * 4))
q = lambda x: s.quantiles(x, n=20)[18]
print("first SSE byte, ms, 60 pairs: direct p50 %.2f p95 %.2f; gateway p50 %.2f p95 %.2f" % (s.median(d), q(d), s.median(g), q(g)))

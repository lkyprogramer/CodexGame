#!/usr/bin/env python3
"""What the PRs of 2026-12-29 changed on the wire, on a live server. usage: http_prs.py <host> <port>"""
import http.client, json, socket, sys, time
H, P = sys.argv[1], int(sys.argv[2]); bad = 0
def say(ok, what):
    global bad; bad += not ok; print("PASS" if ok else "FAIL", what)
def post(path, body, hd={}):
    c = http.client.HTTPConnection(H, P, timeout=120); c.request("POST", path, json.dumps(body), {"Content-Type": "application/json", **hd}); r = c.getresponse(); return r, r.read()
M = "openclaw/Qwen4-35B-A3B"; msg = [{"role": "user", "content": "Say hello."}]
base = {"model": M, "messages": msg, "max_tokens": 8, "enable_thinking": False}
def metric(name):
    c = http.client.HTTPConnection(H, P, timeout=20); c.request("GET", "/metrics"); t = c.getresponse().read().decode()
    return {l.rsplit(" ", 1)[0]: float(l.rsplit(" ", 1)[1]) for l in t.splitlines() if l.startswith(name)}
r, b = post("/v1/chat/completions", base, {"x-request-id": "mine-1"}); say(r.status == 200 and r.getheader("x-request-id") == "mine-1", "a client's id comes back (%s)" % r.getheader("x-request-id"))
r, b = post("/v1/chat/completions", dict(base, stream=True)); say(r.status == 200 and (r.getheader("x-request-id") or "").startswith("req_") and b.rstrip().endswith(b"[DONE]"), "a stream has an id of the server's")
r, b = post("/nope", {}); say(r.status == 404 and (r.getheader("x-request-id") or "").startswith("req_"), "an error has one")
tool = lambda **k: [{"type": "function", "function": {"name": "f", "parameters": {"type": "object", "properties": {"x": {"type": "string"}}}, **k}}]
for name, tools, want in [("strict true", tool(strict=True), 400), ("web_search", [{"type": "web_search"}], 400), ("strict false", tool(strict=False), 200), ("plain", tool(), 200)]:
    r, b = post("/v1/chat/completions", dict(base, tools=tools)); say(r.status == want, "chat tools %s: %d %s" % (name, r.status, b[:110].decode(errors="replace") if want == 400 else ""))
r, b = post("/v1/responses", {"model": M, "input": "Say hello.", "max_output_tokens": 8, "tools": [{"type": "function", "name": "f", "parameters": {"type": "object", "properties": {}}}]}); say(r.status == 200, "responses with a tool: %d" % r.status)
# three requests in one write
s = socket.create_connection((H, P), 30); one = lambda i, last: ("GET /v1/models HTTP/1.1\r\nHost: %s:%d\r\nx-request-id: p%d\r\n%s\r\n" % (H, P, i, "Connection: close\r\n" if last else "")).encode()
s.sendall(one(1, 0) + one(2, 0) + one(3, 1)); got = b""
while True:
    x = s.recv(65536)
    if not x: break
    got += x
ids = [l.split(b": ")[1].decode() for l in got.split(b"\r\n") if l.lower().startswith(b"x-request-id: ")]; say(ids == ["p1", "p2", "p3"], "three requests in one write: %s" % ids)
# a body over 64 KiB, another request right behind it
big = json.dumps(dict(base, messages=[{"role": "user", "content": "word " * 30000 + "\nSay hello."}])).encode(); hd = "POST /v1/chat/completions HTTP/1.1\r\nHost: %s:%d\r\nContent-Type: application/json\r\nContent-Length: %d\r\nx-request-id: big\r\n\r\n" % (H, P, len(big))
s = socket.create_connection((H, P), 120); s.sendall(hd.encode() + big + one(9, 1)); got = b""
while True:
    x = s.recv(65536)
    if not x: break
    got += x
say(got.count(b"HTTP/1.1 200 OK") == 2 and b"x-request-id: big" in got and b"x-request-id: p9" in got, "a body of %d bytes and a request behind it" % len(big))
# a client that goes away in the middle of a stream
long = [("/v1/chat/completions", dict(base, stream=True, max_tokens=4000, messages=[{"role": "user", "content": "Count from 1 to 2000, one number a line."}])), ("/v1/responses", {"model": M, "stream": True, "max_output_tokens": 4000, "input": "Count from 1 to 2000, one number a line."})]
m0 = metric("astral_stream_outcomes_total")
for path, body in long:
    d = json.dumps(body).encode(); s = socket.create_connection((H, P), 60)
    s.sendall(("POST %s HTTP/1.1\r\nHost: %s:%d\r\nContent-Type: application/json\r\nContent-Length: %d\r\n\r\n" % (path, H, P, len(d))).encode() + d); n = 0
    while n < 4000: n += len(s.recv(4096))
    s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, b"\x01\x00\x00\x00\x00\x00\x00\x00"); s.close()
time.sleep(3); m1 = metric("astral_stream_outcomes_total"); d = {k: m1[k] - m0.get(k, 0) for k in m1 if m1[k] != m0.get(k, 0)}
say(sum(v for k, v in d.items() if "client_disconnected" in k) == 2, "two clients gone in a stream: %s" % d)
r, b = post("/v1/chat/completions", base); say(r.status == 200, "a request after them")
sys.exit(bool(bad))

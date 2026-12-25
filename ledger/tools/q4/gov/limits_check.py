#!/usr/bin/env python3
"""limits_check.py <host> <port>: the HTTP limits of security batches 4 and 6 against a running lab server."""
import http.client, json, socket, sys, threading, time
H, P = sys.argv[1], int(sys.argv[2])
bad = 0
def say(ok, what):
    global bad
    bad += not ok
    print("PASS" if ok else "FAIL", what, flush=True)
def post(path, body, t=60):
    c = http.client.HTTPConnection(H, P, timeout=t); t0 = time.time()
    try:
        c.request("POST", path, body if isinstance(body, bytes) else json.dumps(body), {"Content-Type": "application/json"})
        r = c.getresponse(); d = r.read()
    except (ConnectionError, http.client.HTTPException) as e:
        return 0, type(e).__name__.encode(), time.time() - t0
    return r.status, d, time.time() - t0
def raw(data):
    s = socket.create_connection((H, P), timeout=20); s.sendall(data); return s
def first(s):
    try: return s.recv(400).split(b"\r\n")[0].decode()
    except OSError as e: return type(e).__name__
def head(n, path="/v1/chat/completions"): return f"POST {path} HTTP/1.1\r\nContent-Type: application/json\r\nContent-Length: {n}\r\n\r\n".encode()
chat = lambda text, **k: {"messages": [{"role": "user", "content": text}], "max_tokens": 8, "temperature": 0, "enable_thinking": False, **k}
s = raw(head((8 << 20) + 1)); say("413" in first(s), "a body over 8 MiB: 413"); s.close()
c, d, t = post("/v1/chat/completions", chat("hi", stop=["a"] * 17)); say(c == 400, "17 stop strings: 400")
c, d, t = post("/v1/chat/completions", chat("hi", stop={"x": "y" * 100000})); say(c == 400 and len(d) < 2000, f"an error repeats at most a little: {len(d)} bytes")
word = "alpha beta gamma delta\n"
c, d, t = post("/v1/chat/completions", {"messages": [{"role": "user", "content": word * 200}] * 1500, "max_tokens": 8})
say(c == 400 and b"context_length_exceeded" in d and b"exceeds the context window" in d, f"a history past the context: {c} in {t:.2f} s")
c, d, t = post("/v1/completions", {"prompt": word * 300000}); say(c == 400 and b"context_length_exceeded" in d, f"a 7 MB prompt: {c} in {t:.2f} s")
c, d, t = post("/tokenize", {"prompt": word * 60000}); j = json.loads(d); say(c == 200 and j["count"] == len(j["tokens"]) > j["max_model_len"], f"/tokenize counts past the context: {j.get('count')} in {t:.2f} s")
slow = [raw(head(100) + b"{") for _ in range(24)]; time.sleep(0.5)
c, d, t = post("/v1/chat/completions", chat("hi")); say(c in (0, 503), f"24 slow bodies: a 25th body gets {c}")
s = raw(b"GET /v1/models HTTP/1.1\r\n\r\n"); say("200" in first(s), "requests without a body are answered meanwhile")
t0 = time.time(); slow[0].settimeout(20)
try: slow[0].recv(1)
except OSError: pass
say(3 < time.time() - t0 < 8, f"a stalled body is dropped after {time.time() - t0:.1f} s")
time.sleep(1); c, d, t = post("/v1/chat/completions", chat("Say hi.")); say(c == 200, f"then chat works again: {c}")
big = (8 << 20) - 1000; hold = [raw(head(big) + b" " * 200000) for _ in range(9)]; got = [None] * 9; time.sleep(0.3)
for i, h in enumerate(hold):
    h.settimeout(0.2)
    try: got[i] = h.recv(40)
    except OSError: got[i] = b""
say(sum(b"503" in g for g in got) >= 1, f"64 MiB of bodies at once: {sum(b'503' in g for g in got)} of 9 refused")
for h in hold: h.close()
for x in slow: x.close()
time.sleep(1)
# A byte after the request, then the client goes: the engine must be free at once.
b = json.dumps(chat("Count from 1 to 100000, one number a line.", max_tokens=20000, stream=True)).encode()
s = raw(head(len(b)) + b + b"x"); s.recv(100); time.sleep(1.5); s.close(); time.sleep(1.0)
c, d, t = post("/v1/chat/completions", chat("Say hi.")); say(c == 200 and t < 2, f"a client that left behind an extra byte is noticed: next answer in {t:.2f} s")
idle = [socket.create_connection((H, P)) for _ in range(24)]; time.sleep(0.2); t0 = time.time()
s = raw(b"GET /health HTTP/1.1\r\n\r\n"); say("200" in first(s) and time.time() - t0 < 1, "24 idle connections: /health is answered")
for x in idle: x.close()
time.sleep(0.5); c, d, t = post("/v1/chat/completions", chat("Say hi.")); say(c == 200, "chat works at the end")
print("PASS all" if not bad else f"FAIL {bad}"); sys.exit(bad > 0)

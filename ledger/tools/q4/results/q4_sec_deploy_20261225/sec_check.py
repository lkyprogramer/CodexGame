#!/usr/bin/env python3
"""On a running server: Host names, and prefix reuse kept apart by cache_salt. usage: sec_check.py <host> <port>"""
import http.client, json, os, sys
host, port = sys.argv[1], int(sys.argv[2])
bad = 0

def ask(method, path, body=None, name=None):
    c = http.client.HTTPConnection(host, port, timeout=120)
    h = {"Host": name or f"{host}:{port}"}
    if body is not None: h["Content-Type"] = "application/json"
    c.request(method, path, None if body is None else json.dumps(body), h)
    r = c.getresponse(); d = r.read(); c.close()
    return r.status, d

def check(what, ok):
    global bad
    bad += not ok; print("PASS" if ok else "FAIL", what)

for name, path, want in [("evil.example", "/v1/models", 403), ("evil.example", "/health", 200), ("localhost", "/v1/models", 200),
                         ("192.0.2.7:28343", "/v1/models", 200), (None, "/v1/models", 200)]:
    s, _ = ask("GET", path, name=name); check(f"Host {name or 'own address'} {path}: {s}", s == want)
s, _ = ask("POST", "/v1/chat/completions", {"messages": [{"role": "user", "content": "x"}], "max_tokens": 1}, "evil.example")
check(f"Host evil.example chat: {s}", s == 403)

mark = os.urandom(8).hex()
text = f"Note {mark}. " + " ".join(f"Item {i} of {mark} is number {i * 7919 % 1009}." for i in range(400))
def cached(salt):
    b = {"messages": [{"role": "user", "content": text + " Say ok."}], "max_tokens": 4, "temperature": 0, "reasoning_effort": "none"}
    if salt: b["cache_salt"] = salt
    s, d = ask("POST", "/v1/chat/completions", b); u = json.loads(d)["usage"]
    return u["prompt_tokens"], u["prompt_tokens_details"]["cached_tokens"]
n, first = cached("a-" + mark); _, again = cached("a-" + mark); _, other = cached("b-" + mark); _, none = cached(None)
print(f"prompt {n} tokens; reused: first {first}, same salt {again}, another salt {other}, no salt {none}")
check("the same salt reuses", again > n // 2)
check("another salt does not", other == 0)
check("no salt does not", none < 1000 or none < n // 4)
print("PASS all" if not bad else f"{bad} failed"); sys.exit(bool(bad))

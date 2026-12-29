#!/usr/bin/env python3
"""v3.0.493: checks of the P0 fixes on a running server (synthetic prompts only). Usage: p0d_http_check.py <host> <port>

stop     three conversations (completion, completion streamed, chat streamed): a greedy request ends at a stop string; its answer has
         text and not the stop string; the follow-up, which extends the prompt by the answer, reuses at least 90% of the first prompt.
refused  malformed requests get their status instead of a closed connection; a well-formed one still works afterwards.
Exit code 1 when a line says FAIL."""
import http.client, json, random, socket, sys, time
H, P = sys.argv[1], int(sys.argv[2])
MODEL = "openclaw/Qwen4-35B-A3B"
bad = 0


def say(ok, text):
    global bad
    bad += not ok
    print(("PASS " if ok else "FAIL ") + text, flush=True)


def post(path, body):
    c = http.client.HTTPConnection(H, P, timeout=300)
    c.request("POST", path, json.dumps(body), {"Content-Type": "application/json"})
    r = c.getresponse()
    raw = r.read()
    c.close()
    if r.status != 200:
        raise RuntimeError("status %d %s" % (r.status, raw[:200]))
    evs = [json.loads(raw)] if not body.get("stream") else [json.loads(l[6:]) for l in raw.split(b"\n") if l.startswith(b"data: ") and l.strip() != b"data: [DONE]"]
    text, finish, usage = "", None, {}
    for e in evs:
        usage = e.get("usage") or usage
        for ch in e.get("choices") or []:
            text += ch.get("text") or (ch.get("delta") or ch.get("message") or {}).get("content") or ""
            finish = ch.get("finish_reason") or finish
    return text, finish, usage, (usage.get("prompt_tokens_details") or {}).get("cached_tokens")


WORDS = "river garden bridge market winter summer valley signal engine harbor lantern copper meadow canyon orbit ledger".split()


def doc(seed):
    r = random.Random(seed)
    return "Record %d.\n" % seed + "\n".join("%d. %s" % (i, " ".join(r.choice(WORDS) for _ in range(12))) for i in range(1, 301))


def conversation(name, seed, chat, stream):
    opt = {"model": MODEL, "temperature": 0, "max_tokens": 400, "stop": ["21"], "stream": stream}
    if stream:
        opt["stream_options"] = {"include_usage": True}
    base = doc(seed)
    if chat:
        opt["enable_thinking"] = False
        msgs = [{"role": "user", "content": base + "\n\nIgnore the record. Count from 1 to 40, separated by commas, digits only."}]
        first = dict(opt, messages=msgs)
        path = "/v1/chat/completions"
    else:
        prompt = base + "\n\nThe integers from 1 to 40: 1, 2, 3, 4, 5, 6, 7,"
        first = dict(opt, prompt=prompt)
        path = "/v1/completions"
    text, finish, usage, cached = post(path, first)
    n = usage.get("prompt_tokens") or 0
    say(finish == "stop" and "20" in text and "21" not in text, "%s: ends at the stop string: finish %s, text %r, prompt %d, cached %s" % (name, finish, text[-24:], n, cached))
    time.sleep(1)
    if chat:
        second = dict(opt, messages=msgs + [{"role": "assistant", "content": text}, {"role": "user", "content": "Now only the numbers from 10 to 25."}])
    else:
        second = dict(opt, prompt=prompt + text + "21, 22, 23. Again from 1: 1, 2, 3,")
    text2, finish2, usage2, cached2 = post(path, second)
    say(cached2 is not None and cached2 >= 0.9 * n > 0, "%s: follow-up reuses the prompt: prompt %s, cached %s of the first %d; finish %s" % (name, usage2.get("prompt_tokens"), cached2, n, finish2))


def raw(data):
    s = socket.create_connection((H, P), timeout=20)
    try:
        s.sendall(data)
        out = b""
        while b"\r\n" not in out:
            b = s.recv(4096)
            if not b:
                break
            out += b
        return out.split(b"\r\n")[0].decode("latin-1") or "closed without an answer"
    except OSError as e:
        return "closed without an answer (%s)" % type(e).__name__
    finally:
        s.close()


for i, (name, chat, stream) in enumerate((("completion", False, False), ("completion streamed", False, True), ("chat streamed", True, True))):
    try:
        conversation(name, 4930 + i, chat, stream)
    except Exception as e:
        say(False, "%s: %s" % (name, e))
head = b"POST /v1/completions HTTP/1.1\r\nHost: a\r\n"
for name, want, data in (
    ("header without a colon", "400", head + b"nonsense\r\n\r\n"),
    ("content-length +5", "400", head + b"Content-Length: +5\r\n\r\nhello"),
    ("content-length 10^12", "413", head + b"Content-Length: 1000000000000\r\n\r\n"),
    ("header line of 20 KiB", "431", head + b"X-A: " + b"a" * 20480 + b"\r\n\r\n"),
    ("transfer-encoding gzip", "501", head + b"Transfer-Encoding: gzip\r\n\r\n"),
    ("chunked and content-length together", "400", head + b"Transfer-Encoding: chunked\r\nContent-Length: 5\r\n\r\n0\r\n\r\n"),
):
    got = raw(data)
    say(got.startswith("HTTP/1.1 " + want), "%s: want %s, got %s" % (name, want, got))
c = http.client.HTTPConnection(H, P, timeout=20)
c.request("GET", "/v1/models", headers={"X-Long": "b" * 8000})
say(c.getresponse().status == 200, "a request with an 8 KB header line still works")
c = http.client.HTTPConnection(H, P, timeout=60)
c.request("POST", "/v1/chat/completions", iter([b'{"max_tokens":1024,"messages":[{"role":"user",', b'"content":"What is 17*23? Reply with the number only."}]}']),
          {"Content-Type": "application/json", "Transfer-Encoding": "chunked"}, encode_chunked=True)
r = c.getresponse(); d = r.read()
say(r.status == 200 and b"391" in d, "a chunked chat request is answered (since fork 37de801; before it: 501)")
sys.exit(1 if bad else 0)

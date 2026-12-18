#!/usr/bin/env python3
"""Q4-21 HTTP gate v2 client (v3.0.357, audit F2/F4/F5): one streamed conversation against astral serve-qwen4 that also judges
the task, not only timing and equality between arms.

Usage: q4_http_ux2.py <url> <corpus.txt> <tokens> <tag> <out.jsonl> [--think] [--grow N] [--answer-tokens N] [--seed S]

Requests (each one json line; timing on the client from just before the request is sent):
  cold          system line (<tag>) + a corpus document fitted by /tokenize to <tokens> minus the growth budget + an ask to
                call lookup_record("chapter-index") first. check: exactly the expected call (name and arguments).
  tool          + the call (ids renumbered) + the tool result (a record with a unique number, 4471, and 12 chapters).
                check: the answer finishes (stop) and states 4471 and 12. Budget --answer-tokens (default 1024).
  followup      + a new user turn. check: a non-empty answer that finishes.
  grow (x N)    + N user turns of about 250 tokens each (later corpus text), each answered briefly: the small appends of a
                long session (no check beyond a finish).
  grow_rewrite  the last grow request with its user turn reworded: history edited near the end after growth (audit F5).
                The server's receipt gives the reused tokens.
  rewrite       the followup request with the first user turn's ask reworded (the v1 rewrite).
Default: temperature 0, effort off (the v1 setting, comparable between arms). --think: reasoning_effort high and the model's
generation_config sampling (temperature 1.0, top_p 0.95, top_k 20, a fixed seed per request): what a client following the
model card gets; arms then differ in text, so compare checks and timing, not hashes.
Per request: ttfb_ms, first_valid_ms, first_content_ms, first_reasoning_ms, tool_call_ms, total_ms, usage, finish,
check (name, pass, detail), hashes and the request id (to join ASTRAL_REQUEST_LOG: reuse, reused_tokens, prefill_ms, mode).
Exit 0 when every request returned 200, 3 when a check failed, 2 otherwise.
"""
import hashlib
import http.client
import json
import sys
import time
import urllib.parse
import urllib.request

FIT_LO = 0.995
TOOLS = [{"type": "function", "function": {
    "name": "lookup_record", "description": "Fetch the archived record for a key from the document database.",
    "parameters": {"type": "object", "properties": {"key": {"type": "string", "description": "record key"}}, "required": ["key"]}}}]
ASK = ("\n\nBefore answering, call lookup_record with key \"chapter-index\" to fetch the archive record for this document. "
       "Then give the record number and the number of chapters from the record, and summarise in three sentences what the text above is about.")
ASK2 = ("\n\nFirst call lookup_record with key \"chapter-index\" to get the archive record. "
        "Then name the three most important people or places in the text above, one sentence each.")
TOOL_RESULT = json.dumps({"key": "chapter-index", "record": "Archive record 4471: catalogued 1998, 12 chapters, condition good."})
FOLLOWUP = "Thanks. In one sentence: which chapter of the record would you read first, and why?"
GROW_ASK = "\n\nReply with the single word OK."
GROW_REWORD = "\n\nReply with the first word of this excerpt only."
EXPECT_CALL = ("lookup_record", {"key": "chapter-index"})


def post_json(url, path, body, timeout=3600):
    req = urllib.request.Request(url + path, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(req, timeout=timeout))


def stream(url, body, timeout=3600):
    u = urllib.parse.urlparse(url)
    c = http.client.HTTPConnection(u.hostname, u.port, timeout=timeout)
    data = json.dumps(dict(body, stream=True, stream_options={"include_usage": True})).encode()
    t0 = time.monotonic()
    c.request("POST", "/v1/chat/completions", body=data, headers={"Content-Type": "application/json"})
    r = c.getresponse()
    ms = lambda: (time.monotonic() - t0) * 1e3
    out = {"status": r.status, "ttfb_ms": None, "first_valid_ms": None, "first_content_ms": None, "first_reasoning_ms": None,
           "tool_call_ms": None, "content": "", "reasoning": "", "tool_calls": [], "finish": None, "usage": None, "id": None, "stream_error": None}
    if r.status != 200:
        out["error"] = r.read().decode(errors="replace")[:400]
        out["total_ms"] = ms()
        return out
    while True:
        line = r.readline()
        if not line:
            break
        line = line.strip()
        if not line.startswith(b"data: "):
            continue
        if out["ttfb_ms"] is None:
            out["ttfb_ms"] = ms()
        payload = line[6:]
        if payload == b"[DONE]":
            break
        ev = json.loads(payload)
        if ev.get("error"):
            out["stream_error"] = ev["error"]
        out["id"] = out["id"] or ev.get("id")
        if ev.get("usage"):
            out["usage"] = ev["usage"]
        for ch in ev.get("choices") or []:
            d = ch.get("delta") or {}
            if d.get("content"):
                out["content"] += d["content"]
                out["first_content_ms"] = out["first_content_ms"] or ms()
                out["first_valid_ms"] = out["first_valid_ms"] or ms()
            if d.get("reasoning_content"):
                out["reasoning"] += d["reasoning_content"]
                out["first_reasoning_ms"] = out["first_reasoning_ms"] or ms()
                out["first_valid_ms"] = out["first_valid_ms"] or ms()
            if d.get("tool_calls"):
                out["tool_calls"] += d["tool_calls"]
                out["tool_call_ms"] = out["tool_call_ms"] or ms()
                out["first_valid_ms"] = out["first_valid_ms"] or ms()
            if ch.get("finish_reason"):
                out["finish"] = ch["finish_reason"]
    out["total_ms"] = ms()
    c.close()
    return out


def fit(url, make, tokens, effort):
    def count(q):
        return post_json(url, "/tokenize", {"messages": make(q), "tools": TOOLS, "reasoning_effort": effort})["count"]
    lo, hi, best = 0, None, None
    c = int(tokens * 3.6)
    for _ in range(40):
        n = count(c)
        if n <= tokens:
            best = (c, n) if best is None or n > best[1] else best
            if n >= FIT_LO * tokens:
                break
            lo = c
        else:
            hi = c
        nxt = int(c * tokens * (1 + FIT_LO) / 2 / n)
        if not (lo < nxt and (hi is None or nxt < hi)):
            nxt = (lo + hi) // 2 if hi is not None else 2 * c
        if nxt == c or (hi is not None and hi - lo <= 1):
            break
        c = nxt
    if best is None:
        raise SystemExit("no prompt of at most %d tokens" % tokens)
    return best


def sha(s):
    return hashlib.sha256(s.encode()).hexdigest()[:16]


def call_check(r):
    calls = r["tool_calls"]
    got = []
    for c in calls:
        try:
            got.append((c["function"]["name"], json.loads(c["function"]["arguments"])))
        except (KeyError, ValueError, TypeError):
            got.append((c.get("function", {}).get("name"), None))
    return {"name": "expected_call", "pass": got == [EXPECT_CALL], "detail": got}


def main(argv):
    if len(argv) < 5:
        raise SystemExit(__doc__)
    url, corpus, tokens, tag, outp = argv[0], argv[1], int(argv[2]), argv[3], argv[4]
    think, grow, answer, seed = False, 16, 1024, 7
    rest = argv[5:]
    while rest:
        if rest[0] == "--think":
            think, rest = True, rest[1:]
        elif rest[0] in ("--grow", "--answer-tokens", "--seed") and len(rest) >= 2:
            v = int(rest[1])
            grow, answer, seed = (v, answer, seed) if rest[0] == "--grow" else (grow, v, seed) if rest[0] == "--answer-tokens" else (grow, answer, v)
            rest = rest[2:]
        else:
            raise SystemExit("bad option " + rest[0])
    effort = "high" if think else "off"
    text = open(corpus, encoding="utf-8").read()
    system = {"role": "system", "content": "Session %s. You are a careful research assistant with access to tools." % tag}

    def doc(chars):
        hay = text[:chars]
        return hay[:hay.rfind("\n") + 1] if "\n" in hay else hay

    def first(chars, ask=ASK):
        return [system, {"role": "user", "content": doc(chars) + ask}]

    # Room for the answers and the growth: each grow turn about 260 tokens with its reply, the tool and followup answers.
    budget = grow * 280 + 2 * answer + 600
    chars, nfit = fit(url, first, tokens - budget, effort)
    base = {"model": "qwen4", "reasoning_effort": effort, "tools": TOOLS}
    if think:
        base.update(temperature=1.0, top_p=0.95, top_k=20)
    else:
        base.update(temperature=0)
    recs, nseed = [], [seed]

    def send(name, msgs, maxt, check=None):
        body = dict(base, messages=msgs, max_tokens=maxt)
        if think:
            body["seed"] = nseed[0]
            nseed[0] += 1
        r = stream(url, body)
        calls = r["tool_calls"]
        chk = check(r) if check and r["status"] == 200 else None
        rec = {"tag": tag, "panel": "think" if think else "greedy", "tokens_target": tokens, "prompt_tokens_fit": nfit, "req": name,
               "status": r["status"], "id": r["id"], "ttfb_ms": r["ttfb_ms"], "first_valid_ms": r["first_valid_ms"],
               "first_content_ms": r["first_content_ms"], "first_reasoning_ms": r["first_reasoning_ms"], "tool_call_ms": r["tool_call_ms"],
               "total_ms": r.get("total_ms"), "usage": r["usage"], "finish": r["finish"], "max_tokens": maxt, "n_tool_calls": len(calls),
               "check": chk, "stream_error": r["stream_error"], "content_sha": sha(r["content"]), "reasoning_sha": sha(r["reasoning"]),
               "tools_sha": sha(json.dumps([[c["function"]["name"], c["function"]["arguments"]] for c in calls])),
               "content": r["content"][:600], "reasoning_chars": len(r["reasoning"]), "tool_calls": calls, "error": r.get("error")}
        recs.append(rec)
        with open(outp, "a") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        return r

    def finished(r):
        return r["finish"] in ("stop", "tool_calls") and not r["stream_error"]

    m0 = first(chars)
    a = send("cold", m0, answer, call_check)
    asst = {"role": "assistant", "content": a["content"] or None}
    if a["tool_calls"]:
        asst["tool_calls"] = [{"id": "call_%d" % i, "type": "function", "function": c["function"]} for i, c in enumerate(a["tool_calls"])]
        m1 = m0 + [asst, {"role": "tool", "tool_call_id": asst["tool_calls"][0]["id"], "content": TOOL_RESULT}]
    else:
        m1 = m0 + [asst, {"role": "user", "content": "Tool result for lookup_record: " + TOOL_RESULT}]
    b = send("tool", m1, answer, lambda r: {"name": "uses_record", "pass": r["finish"] == "stop" and "4471" in r["content"] and "12" in r["content"],
                                            "detail": {"finish": r["finish"], "4471": "4471" in r["content"], "12": "12" in r["content"]}})
    m2 = m1 + [{"role": "assistant", "content": b["content"]}, {"role": "user", "content": FOLLOWUP}]
    c = send("followup", m2, answer, lambda r: {"name": "answers", "pass": finished(r) and bool(r["content"].strip()), "detail": r["finish"]})
    msgs = m2 + [{"role": "assistant", "content": c["content"]}]
    pos = chars
    last = None
    for k in range(grow):
        piece = text[pos:pos + 1000]
        pos += 1000
        last = msgs + [{"role": "user", "content": "Excerpt %d:\n%s" % (k + 1, piece)}]
        g = send("grow", [dict(m) for m in last[:-1]] + [{"role": "user", "content": last[-1]["content"] + GROW_ASK}], 16 if not think else 256,
                 lambda r: {"name": "finishes", "pass": r["status"] == 200 and not r["stream_error"], "detail": r["finish"]})
        msgs = last[:-1] + [{"role": "user", "content": last[-1]["content"] + GROW_ASK}, {"role": "assistant", "content": g["content"]}]
    if last is not None:
        send("grow_rewrite", last[:-1] + [{"role": "user", "content": last[-1]["content"] + GROW_REWORD}], 16 if not think else 256,
             lambda r: {"name": "finishes", "pass": r["status"] == 200 and not r["stream_error"], "detail": r["finish"]})
    send("rewrite", first(chars, ASK2) + m2[2:], answer, lambda r: {"name": "answers", "pass": finished(r) and bool((r["content"] or "").strip() or r["tool_calls"]), "detail": r["finish"]})
    if any(r["status"] != 200 for r in recs):
        return 2
    return 3 if any(r["check"] is not None and not r["check"]["pass"] for r in recs) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

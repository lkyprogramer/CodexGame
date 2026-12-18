#!/usr/bin/env python3
"""Q4-21 HTTP user-experience probe (v3.0.339; v3.0.340: shared tags, renumbered tool ids, followup before rewrite; v3.0.341: tools_sha over name and arguments, not the boot-dependent ids): what a real client sees from an astral serve-qwen4 server.

Usage: q4_http_ux.py <url> <corpus.txt> <tokens> <tag> <out.jsonl> [--effort off|low|high] [--max-tokens N] [--offset CHARS]

One conversation of four streamed /v1/chat/completions requests (temperature 0, tools offered), each timed on the
client with time.monotonic() from just before the request is sent:
  cold     system line (unique to <tag>, so no earlier prefix is reused) + a user turn of a corpus document (fitted to
           <tokens> prompt tokens by the server's /tokenize, tools included) asking to call lookup_record first;
  tool     the same messages + the assistant's answer (its tool calls, ids renumbered call_0.. so that the prompt does not
           depend on the server's boot id) + a tool result: the append a tool loop sends;
  followup the tool request + its answer + a new user turn;
  rewrite  the followup request with the first user turn's closing question reworded: history edited near its end.
<tag> goes into the system line: give both arms of a comparison the same tag (the same prompts), other runs other tags.
Per request, one json line: ttfb_ms (first SSE event), first_valid_ms (first non-empty content, reasoning or tool call),
first_content_ms, first_reasoning_ms, tool_call_ms (the chunk carrying complete tool calls; Qwen4's server sends them
at the end) and whether every call's arguments parse as JSON, total_ms, prompt_tokens / completion_tokens (usage),
finish, the content, reasoning and tool calls and their sha256, and the server's request id (matched against
ASTRAL_REQUEST_LOG for reuse / reused_tokens / prefill_ms).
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
       "Then summarise in three sentences what the text above is about.")
ASK2 = ("\n\nFirst call lookup_record with key \"chapter-index\" to get the archive record. "
        "Then name the three most important people or places in the text above, one sentence each.")
TOOL_RESULT = json.dumps({"key": "chapter-index", "record": "Archive record 4471: catalogued 1998, 12 chapters, condition good."})
FOLLOWUP = "Thanks. In one sentence: which chapter of the record would you read first, and why?"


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
           "tool_call_ms": None, "content": "", "reasoning": "", "tool_calls": [], "finish": None, "usage": None, "id": None}
    if r.status != 200:
        out["error"] = r.read().decode(errors="replace")[:400]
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


def main(argv):
    if len(argv) < 5:
        raise SystemExit(__doc__)
    url, corpus, tokens, tag, outp = argv[0], argv[1], int(argv[2]), argv[3], argv[4]
    opts = {"--effort": "off", "--max-tokens": "256", "--offset": "0"}
    rest = argv[5:]
    while rest:
        if rest[0] not in opts or len(rest) < 2:
            raise SystemExit("bad option " + rest[0])
        opts[rest[0]] = rest[1]
        rest = rest[2:]
    effort, maxt, off = opts["--effort"], int(opts["--max-tokens"]), int(opts["--offset"])
    text = open(corpus, encoding="utf-8").read()[off:]
    system = {"role": "system", "content": "Session %s. You are a careful research assistant with access to tools." % tag}

    def doc(chars):
        hay = text[:chars]
        return hay[:hay.rfind("\n") + 1] if "\n" in hay else hay

    def first(chars, ask=ASK):
        return [system, {"role": "user", "content": doc(chars) + ask}]

    chars, nfit = fit(url, first, tokens, effort)
    base = {"model": "qwen4", "temperature": 0, "max_tokens": maxt, "reasoning_effort": effort, "tools": TOOLS}
    recs = []

    def send(name, msgs):
        r = stream(url, dict(base, messages=msgs))
        calls = r["tool_calls"]
        args_ok = all(isinstance(json.loads(c["function"]["arguments"]), dict) for c in calls) if calls else None
        rec = {"tag": tag, "tokens_target": tokens, "prompt_tokens_fit": nfit, "req": name, "status": r["status"], "id": r["id"],
               "ttfb_ms": r["ttfb_ms"], "first_valid_ms": r["first_valid_ms"], "first_content_ms": r["first_content_ms"],
               "first_reasoning_ms": r["first_reasoning_ms"], "tool_call_ms": r["tool_call_ms"], "tool_args_json": args_ok,
               "total_ms": r.get("total_ms"), "usage": r["usage"], "finish": r["finish"], "n_tool_calls": len(calls),
               "content_sha": sha(r["content"]), "reasoning_sha": sha(r["reasoning"]), "tools_sha": sha(json.dumps([[c["function"]["name"], c["function"]["arguments"]] for c in calls])),
               "content": r["content"][:600], "tool_calls": calls, "error": r.get("error")}
        recs.append(rec)
        with open(outp, "a") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        return r

    m0 = first(chars)
    a = send("cold", m0)
    asst = {"role": "assistant", "content": a["content"] or None}
    if a["tool_calls"]:
        asst["tool_calls"] = [{"id": "call_%d" % i, "type": "function", "function": c["function"]} for i, c in enumerate(a["tool_calls"])]
        m1 = m0 + [asst, {"role": "tool", "tool_call_id": asst["tool_calls"][0]["id"], "content": TOOL_RESULT}]
    else:
        m1 = m0 + [asst, {"role": "user", "content": "Tool result for lookup_record: " + TOOL_RESULT}]
    b = send("tool", m1)
    m2 = m1 + [{"role": "assistant", "content": b["content"]}, {"role": "user", "content": FOLLOWUP}]
    send("followup", m2)
    send("rewrite", first(chars, ASK2) + m2[2:])
    return 0 if all(r["status"] == 200 for r in recs) else 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

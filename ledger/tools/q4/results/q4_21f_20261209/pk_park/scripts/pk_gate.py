"""Q4-22 park gate (2026-12-13). Phases:
  ref   A1 A2 A3 B1 B2 C1 C2            (each conversation uninterrupted)
  test  A1 A2 B1 C1 B2 C2 A3            (interleaved: parked / unparked)
  big   ~196K main with subagents: TTFT after a subagent, park times, clamp and overflow wording
Writes <out>/<phase>.json (per request: id, content, usage, wall/first times)."""
import json, sys, time, urllib.request, urllib.error
U = "http://127.0.0.1:18344"
phase, out, corpus_path = sys.argv[1], sys.argv[2], sys.argv[3]
corpus = open(corpus_path).read()
def post(path, body, timeout=1200):
    r = urllib.request.Request(U + path, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    t0 = time.time()
    try:
        with urllib.request.urlopen(r, timeout=timeout) as f:
            return f.status, json.loads(f.read()), time.time() - t0
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()[:400], time.time() - t0
def stream(body):
    r = urllib.request.Request(U + "/v1/chat/completions", data=json.dumps(dict(body, stream=True, stream_options={"include_usage": True})).encode(), headers={"Content-Type": "application/json"})
    t0 = time.time(); first = None; text = ""; rid = None; usage = None; fin = None
    with urllib.request.urlopen(r, timeout=1200) as f:
        for line in f:
            line = line.decode().strip()
            if not line.startswith("data: ") or line == "data: [DONE]": continue
            o = json.loads(line[6:]); rid = o.get("id", rid)
            if o.get("usage"): usage = o["usage"]
            for ch in o.get("choices") or []:
                d = ch.get("delta", {})
                piece = (d.get("content") or "") + (d.get("reasoning_content") or "")
                if piece and first is None: first = time.time() - t0
                text += d.get("content") or ""
                fin = ch.get("finish_reason") or fin
    return {"id": rid, "first_s": first, "wall_s": time.time() - t0, "content": text, "usage": usage, "finish": fin}
def ntok(msgs):
    return post("/tokenize", {"messages": msgs})[1]["count"]
def fit(text, n):
    lo, hi = 0, len(text)
    while hi - lo > 1000:
        mid = (lo + hi) // 2
        if ntok([{"role": "user", "content": text[:mid]}]) < n: lo = mid
        else: hi = mid
    return text[:lo]
L = len(corpus)
SYS = {"role": "system", "content": "You are a careful assistant. Answer in at most two sentences."}
def conv(doc, qs):
    return {"msgs": [SYS, {"role": "user", "content": doc + "\n\n" + qs[0]}], "qs": qs[1:]}
base = {"max_tokens": 96, "reasoning_effort": "off"}
res = []
def turn(name, c, extra=None):
    body = dict(base, messages=c["msgs"], **(extra or {}))
    r = stream(body)
    r["name"] = name
    res.append(r)
    c["msgs"] = c["msgs"] + [{"role": "assistant", "content": r["content"]}]
    if c["qs"]:
        c["msgs"] = c["msgs"] + [{"role": "user", "content": c["qs"].pop(0)}]
    print(name, r["id"], round(r["first_s"] or -1, 3), round(r["wall_s"], 3), (r["usage"] or {}).get("prompt_tokens"), repr(r["content"][:50]), flush=True)
if phase in ("ref", "test"):
    A = conv(fit(corpus, 150000), ["What is the first chapter about?", "Name one character.", "Summarize the ending in one sentence."])
    B = conv(fit(corpus[L // 2:], 12000), ["List three keywords.", "Which keyword is most important?"])
    C = conv(fit(corpus[L // 3:], 10000), ["What is the tone?", "Give one quote."])
    samp = {"temperature": 0.7, "seed": 7}
    order = {"ref": ["A1", "A2", "A3", "B1", "B2", "C1", "C2"], "test": ["A1", "A2", "B1", "C1", "B2", "C2", "A3"]}[phase]
    for name in order:
        c = {"A": A, "B": B, "C": C}[name[0]]
        turn(name, c, samp if name == "C2" else (dict(reasoning_effort="high", max_tokens=400) if name == "B2" else None))
elif phase == "big":
    A = conv(fit(corpus, 196000), ["What is the first chapter about?", "Name one character.", "Summarize the ending in one sentence.", "Name another character."])
    B = conv(fit(corpus[L // 2:], 12000), ["List three keywords.", "Why?"])
    D = conv(fit(corpus[L // 3:], 30000), ["What is the tone?", "Give one quote."])
    E = conv(fit(corpus[2 * L // 3:], 30000), ["Who speaks first?"])
    for name, c in [("A1", A), ("A2", A), ("B1", B), ("D1", D), ("B2", B), ("A3", A), ("E1", E), ("D2", D), ("A4", A)]:
        turn(name, c)
    big = A["msgs"][:-1] + [{"role": "user", "content": "Continue."}]
    s, b, t = post("/v1/chat/completions", dict(base, messages=big, max_tokens=32768))
    res.append({"name": "clamp", "status": s, "finish": b["choices"][0]["finish_reason"] if s == 200 else str(b)[:300], "wall_s": t})
    over = [SYS, {"role": "user", "content": corpus[:900000]}]
    s, b, t = post("/v1/chat/completions", dict(base, messages=over))
    res.append({"name": "overflow", "status": s, "body": str(b)[:300]})
    print(res[-2:], flush=True)
json.dump(res, open(out + "/" + phase + ".json", "w"), indent=1)

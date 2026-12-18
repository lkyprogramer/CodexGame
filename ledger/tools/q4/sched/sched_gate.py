"""Q4-25 scheduler gates (v3.0.462), against the lab server on 127.0.0.1:18344 (ASTRAL_SCHED as the phase sets it). Three pairs
k = 0..2, each a background-sized request B_k (~60K-token document, cold) and an interactive one I_k (~2K, cold), greedy, 64 tokens:
  solo     B_k alone, then I_k alone (the reference outputs and I's TTFT on an idle server)
  overlap  B_k sent, I_k sent 1.5 s later (during B's prefill); B with x-astral-priority: background when HP_BG=1, no header
           otherwise (then only the cost rule can make B give way)
Writes <out>/<phase>.json: per request name, id, first_s, wall_s, usage, finish, content.
usage: python3 -I sched_gate.py <phase> <out dir> <corpus>"""
import json, os, sys, threading, time, urllib.request
U = "http://127.0.0.1:18344"
phase, out, corpus_path = sys.argv[1], sys.argv[2], sys.argv[3]
corpus = open(corpus_path).read()
def post(path, body, timeout=600):
    r = urllib.request.Request(U + path, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(r, timeout=timeout) as f:
        return json.loads(f.read())
def stream(body, headers=None):
    h = {"Content-Type": "application/json"}
    h.update(headers or {})
    r = urllib.request.Request(U + "/v1/chat/completions", data=json.dumps(dict(body, stream=True, stream_options={"include_usage": True})).encode(), headers=h)
    t0 = time.time(); first = None; text = ""; rid = None; usage = None; fin = None
    with urllib.request.urlopen(r, timeout=1800) as f:
        for line in f:
            line = line.decode().strip()
            if not line.startswith("data: ") or line == "data: [DONE]":
                continue
            o = json.loads(line[6:]); rid = o.get("id", rid)
            if o.get("usage"):
                usage = o["usage"]
            for ch in o.get("choices") or []:
                d = ch.get("delta", {})
                piece = (d.get("content") or "") + (d.get("reasoning_content") or "")
                if piece and first is None:
                    first = time.time() - t0
                text += d.get("content") or ""
                fin = ch.get("finish_reason") or fin
    return {"id": rid, "t0": t0, "first_s": first, "wall_s": time.time() - t0, "content": text, "usage": usage, "finish": fin}
def ntok(text):
    return post("/tokenize", {"messages": [{"role": "user", "content": text}]})["count"]
def fit(text, n):
    lo, hi = 0, len(text)
    while hi - lo > 1000:
        mid = (lo + hi) // 2
        if ntok(text[:mid]) < n:
            lo = mid
        else:
            hi = mid
    return text[:lo]
SYS = {"role": "system", "content": "You are a careful assistant. Answer in at most two sentences."}
base = {"max_tokens": 64, "reasoning_effort": "off"}
def body(doc, q):
    return dict(base, messages=[SYS, {"role": "user", "content": doc + "\n\n" + q}])
L = len(corpus)
pairs = []
for k in range(3):
    b = fit(corpus[(k * 977_003) % (L - 400_000):][:400_000], 60_000)
    i = fit(corpus[(k * 977_003 + 600_000) % (L - 20_000):][:20_000], 2_000)
    pairs.append((body(b, "Summarize the document's first section in two sentences."), body(i, "What is this passage about? One sentence.")))
res = []
def rec(name, r):
    r["name"] = name
    res.append(r)
    print(name, r["id"], round(r["first_s"] or -1, 3), round(r["wall_s"], 3), flush=True)
for k, (b, i) in enumerate(pairs):
    if phase == "solo":
        rec("B%d" % k, stream(b))
        rec("I%d" % k, stream(i))
    elif phase == "overlap":
        hb = {"x-astral-priority": "background"} if os.environ.get("HP_BG") == "1" else {}
        box = {}
        th = threading.Thread(target=lambda: box.update(r=stream(b, hb)))
        th.start()
        time.sleep(1.5)
        ri = stream(i)
        th.join()
        rec("B%d" % k, box["r"])
        rec("I%d" % k, ri)
        time.sleep(1.0)
json.dump(res, open(os.path.join(out, phase + ".json"), "w"), indent=1)

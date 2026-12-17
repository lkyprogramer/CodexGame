"""Q4-24 host-tier gates (v3.0.460), against the lab server on 127.0.0.1:18344. Phases:
  ref    each conversation uninterrupted:               A1 A2 A3e A4  B1 B2 B3  C1 C2  D1 D2
  test   interleaved (PARK=2000 MiB, host tier on):      A1 A2 B1 C1 B2 D1 A3e C2 B3 D2 A4
  test2  the test order with PARK=400 MiB (states that do not fit the device go straight to the host)
         A ~120K, B ~30K, C ~20K, D ~12K tokens; A3e rewrites A's last answer (a rewind to the prompt-end checkpoint);
         C2 is sampled (seed 7). Every answer must equal ref's (G1).
  g2     main M ~196K and six subagents S1-S6 (10K-40K), three rounds of S_i then M (G2)
  g3     one ~32K conversation, four turns of up to 512 tokens each (G3: decode speed, old vs new binary)
  press  32 conversations of ~40K tokens (F0-F31, each from its own corpus offset), then two new texts of ~16K tokens (N0, N1:
         words of the corpus shuffled with seed HP_SEED, so their PLE rows are not those of earlier runs) with 256 tokens each,
         then two filled conversations resumed (R0, R1): host tier pressure against the page cache of the host tables
Writes <out>/<phase>.json: per request name, id, first_s, wall_s, usage, finish, content.
usage: python3 -I hp_gate.py <phase> <out dir> <corpus>"""
import json, os, random, sys, time, urllib.request, urllib.error
U = "http://127.0.0.1:18344"
phase, out, corpus_path = sys.argv[1], sys.argv[2], sys.argv[3]
corpus = open(corpus_path).read()
L = len(corpus)
def post(path, body, timeout=1200):
    r = urllib.request.Request(U + path, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(r, timeout=timeout) as f:
        return json.loads(f.read())
def stream(body):
    r = urllib.request.Request(U + "/v1/chat/completions", data=json.dumps(dict(body, stream=True, stream_options={"include_usage": True})).encode(), headers={"Content-Type": "application/json"})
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
    return {"id": rid, "first_s": first, "wall_s": time.time() - t0, "content": text, "usage": usage, "finish": fin}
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
SYS = {"role": "system", "content": "You are a careful assistant. Answer in at most two sentences unless asked for more."}
def conv(doc, qs):
    return {"msgs": [SYS, {"role": "user", "content": doc + "\n\n" + qs[0]}], "qs": qs[1:]}
base = {"max_tokens": 96, "reasoning_effort": "off"}
res = []
def turn(name, c, extra=None, edit=False):
    if edit:
        # The last answer rewritten: the prompt leaves the held history inside that turn and continues the previous prompt.
        m = c["msgs"]
        assert m[-2]["role"] == "assistant" and m[-1]["role"] == "user"
        c["msgs"] = m[:-2] + [{"role": "assistant", "content": "I am not sure."}, m[-1]]
    r = stream(dict(base, messages=c["msgs"], **(extra or {})))
    r["name"] = name
    res.append(r)
    c["msgs"] = c["msgs"] + [{"role": "assistant", "content": r["content"]}]
    if c["qs"]:
        c["msgs"] = c["msgs"] + [{"role": "user", "content": c["qs"].pop(0)}]
    print(name, r["id"], round(r["first_s"] or -1, 3), round(r["wall_s"], 3), (r["usage"] or {}).get("prompt_tokens"), repr(r["content"][:40]), flush=True)
if phase in ("ref", "test", "test2"):
    A = conv(fit(corpus, 120000), ["What is the first chapter about?", "Name one character.", "Summarize the ending in one sentence.", "Name another character."])
    B = conv(fit(corpus[L // 2:], 30000), ["List three keywords.", "Which keyword is most important?", "Why?"])
    C = conv(fit(corpus[L // 3:], 20000), ["What is the tone?", "Give one quote."])
    D = conv(fit(corpus[2 * L // 3:], 12000), ["Who speaks first?", "What happens next?"])
    order = {"ref": "A1 A2 A3e A4 B1 B2 B3 C1 C2 D1 D2", "test": "A1 A2 B1 C1 B2 D1 A3e C2 B3 D2 A4"}[phase if phase == "ref" else "test"].split()
    for name in order:
        c = {"A": A, "B": B, "C": C, "D": D}[name[0]]
        turn(name, c, {"temperature": 0.7, "seed": 7} if name == "C2" else None, edit=name.endswith("e"))
elif phase == "g2":
    base = {"max_tokens": 48, "reasoning_effort": "off"}
    M = conv(fit(corpus, 196000), ["What is the first chapter about?"] + ["Name one detail from part %d of the text." % k for k in range(1, 19)])
    sizes = [10000, 15000, 20000, 25000, 30000, 40000]
    S = [conv(fit(corpus[(i + 1) * L // 8:], n), ["List three keywords.", "Which one matters most?", "Give one quote."]) for i, n in enumerate(sizes)]
    turn("M0", M)
    for r in range(3):
        for i in range(6):
            turn("S%d.%d" % (i + 1, r + 1), S[i])
            turn("M%d.%d" % (r + 1, i + 1), M)
elif phase == "g3":
    base = {"max_tokens": 512, "reasoning_effort": "off"}
    G = conv(fit(corpus[L // 4:], 32000), ["Write a 600-word technical overview of the documents above, section by section.", "Now write a 600-word tutorial based on them, with numbered steps.", "Write 600 words comparing the tools they describe.", "Write a 600-word FAQ about them."])
    for k in range(4):
        turn("G%d" % (k + 1), G)
elif phase == "press":
    base = {"max_tokens": 32, "reasoning_effort": "off"}
    F = []
    for i in range(32):
        off = i * L // 32
        c = conv(fit(corpus[off:] + "\n" + corpus[:off], 40000), ["List three keywords.", "Which one matters most?"])
        turn("F%d" % i, c)
        F.append(c)
    base = {"max_tokens": 256, "reasoning_effort": "off"}
    words = corpus.split()
    seed = int(os.environ.get("HP_SEED", "1"))
    for k in range(2):
        rnd = random.Random(seed + k)
        text = " ".join(rnd.choice(words) for _ in range(40000))
        turn("N%d" % k, conv(fit(text, 16000), ["Summarize the text above in detail."]))
    turn("R0", F[0])
    turn("R1", F[16])
json.dump(res, open(out + "/" + phase + ".json", "w"), indent=1)

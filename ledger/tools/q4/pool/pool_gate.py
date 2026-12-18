"""Q4-26 shared prefix gates (v3.0.463), against the lab server on 127.0.0.1:18344. A client-like prefix PX (tools and a system
message, ~8K tokens) is shared by three new conversations N1-N3 (each its own question on its own corpus part, ~1K tokens), with
an unrelated conversation (O1, O2, ~12K tokens, short system message) between them so that the session holds something else:
and N4, the same tools with another system message (another working directory, say):
  A    N1 O1 N2 O2 N3 O3 N4   (pool on: N1 misses and stores the tools turn and PX, N2 and N3 start from PX, N4 from the tools
                               turn and stores its own)
  B    N4 O1 N3 O2 N2 O3 N1   (pool on: N4 misses, N3 starts from the tools turn, N2 and N1 from PX): every answer equal to A's
                               (a start from the pool answers as a miss)
  big  a ~139K-token prefix (520 tools, the size the Codex App with plugins sent) with two new conversations: M1 (miss), O1,
       M2 (from the pool)
Greedy, reasoning off, 64 tokens. Writes <out>/<phase>.json: per request name, id, first_s, wall_s, usage, finish, content.
usage: python3 -I pool_gate.py <A|B|big> <out dir> <corpus>"""
import json, os, random, sys, time, urllib.request
U = "http://127.0.0.1:18344"
phase, out, corpus_path = sys.argv[1], sys.argv[2], sys.argv[3]
corpus = open(corpus_path).read()
L = len(corpus)
def post(path, body, timeout=600):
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
def ntok(body):
    return post("/tokenize", body)["count"]
words = corpus[:2_000_000].split()
def tools(n, seed):
    r = random.Random(seed)
    out = []
    for i in range(n):
        desc = " ".join(r.choice(words) for _ in range(40))
        props = {"arg%d" % j: {"type": r.choice(["string", "integer", "boolean"]), "description": " ".join(r.choice(words) for _ in range(8))} for j in range(4)}
        out.append({"type": "function", "function": {"name": "tool_%d_%04d" % (seed, i), "description": desc, "parameters": {"type": "object", "properties": props, "required": ["arg0"]}}})
    return out
def part(k, n):
    s = (k * 1_234_567) % (L - 20 * n)
    return corpus[s:s + 6 * n]
SHORT = {"role": "system", "content": "You are a careful assistant. Answer in at most two sentences."}
base = {"max_tokens": 64, "reasoning_effort": "off"}
def new_conv(px_sys, px_tools, k, q):
    return dict(base, messages=[{"role": "system", "content": px_sys}, {"role": "user", "content": part(100 + k, 1000)[:4000] + "\n\n" + q}], tools=px_tools)
def other(k):
    return dict(base, messages=[SHORT, {"role": "user", "content": part(200 + k, 12000)[:60000] + "\n\nWhat is the passage about? One sentence."}])
QS = ["Which tool would you use to look up a word? Answer with its name and one reason.", "Summarize the passage above in one sentence.", "Name two topics the passage mentions."]
res = []
def run(name, body):
    r = stream(body)
    r["name"] = name
    r["prompt_tokens"] = (r.get("usage") or {}).get("prompt_tokens")
    res.append(r)
    print(name, r["id"], round(r["first_s"] or -1, 3), round(r["wall_s"], 3), r["prompt_tokens"], flush=True)
if phase in ("A", "B"):
    px_sys = "You are a coding agent working in a repository. Follow these instructions.\n\n" + part(1, 3000)[:14000]
    px_tools = tools(24, 1)
    print("PX tokens (system + tools, with an empty user turn):", ntok({"messages": [{"role": "system", "content": px_sys}], "tools": px_tools}), flush=True)
    px_sys2 = "You are a coding agent working in another repository. Follow these instructions.\n\n" + part(2, 3000)[:14000]
    order = ["N1", "O1", "N2", "O2", "N3", "O3", "N4"] if phase == "A" else ["N4", "O1", "N3", "O2", "N2", "O3", "N1"]
    for name in order:
        k = int(name[1])
        if name == "N4":
            run(name, new_conv(px_sys2, px_tools, 4, QS[1]))
        else:
            run(name, new_conv(px_sys, px_tools, k, QS[k - 1]) if name[0] == "N" else other(k))
elif phase == "big":
    big_sys = "You are an agent with many connected apps. Use the tools below when they fit."
    big_tools = tools(520, 2)
    print("big prefix tokens:", ntok({"messages": [{"role": "system", "content": big_sys}], "tools": big_tools}), flush=True)
    run("M1", new_conv(big_sys, big_tools, 1, QS[0]))
    run("O1", other(1))
    run("M2", new_conv(big_sys, big_tools, 2, QS[1]))
json.dump(res, open(os.path.join(out, phase + ".json"), "w"), indent=1)

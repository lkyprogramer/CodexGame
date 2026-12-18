"""v3.0.465 GPU gate driver (thinking budget): one request sequence against the lab server on 127.0.0.1:18344, one at a time, then
the lab request log read back. All requests ask the same reasoning question (thinking at the default effort), max 1200 tokens; the
sampled ones carry seed 11 and the server's default sampling (ASTRAL_Q4_DEFAULT_SAMPLING=1).
  plain   G greedy, S sampled, GP greedy plain (speculative false), SP sampled plain
  budget  G64 S64 GP64 SP64 (the same with thinking_token_budget 64; GP64 with the alias thinking_budget), GBIG (budget 100000),
          GOFF (effort off with a budget: none applies), G1 (budget 1)
  env     (server with ASTRAL_Q4_THINKING_BUDGET=64) G, GBIG, and RESP: a /v1/responses request (high effort, 1200 tokens)
Writes <dir>/answers.json: per request its name, mode, finish, think_budget / think_tokens / think_forced (None when not logged), the
output ids (lab prompt) and whether the reasoning text ends with the closing sentence.
usage: python3 -I tb_gate.py <plain|budget|env> <dir>"""
import json, sys, time, urllib.request

U = "http://127.0.0.1:18344"
SEQ, D = sys.argv[1], sys.argv[2]
Q = "How many positive integers less than 1000 are divisible by 7 but not by 11? Explain the count briefly."
END = "Considering the limited time by the user, I have to give the solution based on the thinking directly now."
G, S = {"temperature": 0}, {"seed": 11}
NOSPEC = {"speculative": False}
REQS = {
    "plain": [("G", G), ("S", S), ("GP", dict(G, **NOSPEC)), ("SP", dict(S, **NOSPEC))],
    "budget": [("G64", dict(G, thinking_token_budget=64)), ("S64", dict(S, thinking_token_budget=64)),
               ("GP64", dict(G, thinking_budget=64, **NOSPEC)), ("SP64", dict(S, thinking_token_budget=64, **NOSPEC)),
               ("GBIG", dict(G, thinking_token_budget=100000)), ("GOFF", dict(G, reasoning_effort="off", thinking_token_budget=64)),
               ("G1", dict(G, thinking_token_budget=1))],
    "env": [("G", G), ("GBIG", dict(G, thinking_token_budget=100000)), ("RESP", None)],
}[SEQ]

def post(path, body):
    r = urllib.request.Request(U + path, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(r, timeout=600) as f:
        return json.load(f)

names, ends = [], []
for n, extra in REQS:
    t = time.time()
    if extra is None:
        a = post("/v1/responses", {"model": "openclaw/Qwen4-35B-A3B", "input": Q, "reasoning": {"effort": "high"}, "max_output_tokens": 1200, "seed": 11})
        reason = " ".join(c.get("text", "") for o in a.get("output", []) if o.get("type") == "reasoning" for c in o.get("content", []))
        fin = a.get("status")
    else:
        a = post("/v1/chat/completions", dict({"messages": [{"role": "user", "content": Q}], "max_tokens": 1200}, **extra))
        m = a["choices"][0]["message"]
        reason, fin = m.get("reasoning_content") or "", a["choices"][0].get("finish_reason")
    names.append(n)
    ends.append(reason.strip().endswith(END))
    print(n, "%.2f s" % (time.time() - t), fin, "reasoning chars", len(reason), "ends with the closing sentence", ends[-1], flush=True)
time.sleep(1)
recs = [json.loads(l) for l in open(D + "/requests.jsonl")]
done = [x["data"] for x in recs if x["event"] == "request_end"]
assert len(done) == len(names), (len(done), len(names))
out = []
for n, e, d in zip(names, ends, done):
    out.append({"name": n, "mode": d["mode"], "finish": d.get("finish"), "think_budget": d.get("think_budget"), "think_tokens": d.get("think_tokens"),
                "think_forced": d.get("think_forced"), "ends_with_close_sentence": e, "tokens": d["tokens"]})
json.dump(out, open(D + "/answers.json", "w"))
for o in out:
    print(json.dumps({k: v for k, v in o.items() if k != "tokens"}), "n", len(o["tokens"]))

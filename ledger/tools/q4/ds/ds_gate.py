"""v3.0.464 GPU gate driver (ASTRAL_Q4_DEFAULT_SAMPLING): one request sequence against the lab server on 127.0.0.1:18344, one
request at a time, then the lab request log read back. Every request carries seed 11; max 384 tokens; thinking at the default.
  plain     R1-R3 chat without sampling fields (R3 with a tool), R4 chat with temperature 0.6 only, C1 /v1/completions without them
  explicit  R1-R3 with the release's fields (temperature 1.0, top_p 0.95, top_k 20), R4 with 0.6 / 0.95 / 20, C1 temperature 0
  zero      R1-R4 with temperature 0, C1 without sampling fields
Writes <dir>/answers.json: per request its name, mode, sampling_filled (None when the binary does not log it), finish, output length
and sha256 of the output ids (lab prompts, no user content).
usage: python3 -I ds_gate.py <plain|explicit|zero> <dir>"""
import hashlib, json, sys, time, urllib.request

U = "http://127.0.0.1:18344"
SEQ, D = sys.argv[1], sys.argv[2]
SYS = "You are a careful assistant. Answer briefly."
TOOL = [{"type": "function", "function": {"name": "get_weather", "description": "Current weather for a city",
         "parameters": {"type": "object", "properties": {"city": {"type": "string"}}, "required": ["city"]}}}]
BASE = {
    "R1": {"messages": [{"role": "system", "content": SYS}, {"role": "user", "content": "In three sentences, why does a binary search need a sorted array?"}]},
    "R2": {"messages": [{"role": "system", "content": SYS}, {"role": "user", "content": "Write a Python function that returns the n-th Fibonacci number iteratively, with a one-line docstring."}]},
    "R3": {"messages": [{"role": "system", "content": SYS}, {"role": "user", "content": "What is the weather in Lisbon right now? Use the tool."}], "tools": TOOL},
    "R4": {"messages": [{"role": "system", "content": SYS}, {"role": "user", "content": "Name four prime numbers between 50 and 80 and explain how you checked one of them."}]},
}
C1 = {"prompt": "The three primary colors of light are", "max_tokens": 64}
REL = {"temperature": 1.0, "top_p": 0.95, "top_k": 20}
SAMP = {
    "plain": {"R1": {}, "R2": {}, "R3": {}, "R4": {"temperature": 0.6}, "C1": {}},
    "explicit": {"R1": REL, "R2": REL, "R3": REL, "R4": {"temperature": 0.6, "top_p": 0.95, "top_k": 20}, "C1": {"temperature": 0}},
    "zero": {"R1": {"temperature": 0}, "R2": {"temperature": 0}, "R3": {"temperature": 0}, "R4": {"temperature": 0}, "C1": {}},
}[SEQ]

def post(path, body):
    r = urllib.request.Request(U + path, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(r, timeout=600) as f:
        return json.load(f)

names = []
for n in ("R1", "R2", "R3", "R4", "C1"):
    if n == "C1":
        body = dict(C1, seed=11, **SAMP[n])
        path = "/v1/completions"
    else:
        body = dict(BASE[n], max_tokens=384, seed=11, **SAMP[n])
        path = "/v1/chat/completions"
    t = time.time()
    a = post(path, body)
    names.append(n)
    print(n, "%.2f s" % (time.time() - t), a["choices"][0].get("finish_reason"), flush=True)
time.sleep(1)
prompts, ends = [], []
for l in open(D + "/requests.jsonl"):
    x = json.loads(l)
    if x["event"] == "request_prompt":
        prompts.append(x["data"])
    elif x["event"] == "request_end":
        ends.append(x["data"])
assert len(ends) == len(names) and len(prompts) == len(names), (len(prompts), len(ends))
out = []
for n, p, e in zip(names, prompts, ends):
    toks = e["tokens"]
    out.append({"name": n, "mode": e["mode"], "filled": p.get("sampling_filled"), "finish": e.get("finish"), "n": len(toks),
                "sha": hashlib.sha256(json.dumps(toks).encode()).hexdigest()[:16]})
json.dump(out, open(D + "/answers.json", "w"), indent=1)
for o in out:
    print(json.dumps(o))

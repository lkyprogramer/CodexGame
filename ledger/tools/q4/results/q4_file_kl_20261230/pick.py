"""Token sequences for QX2-K from the task runs' request logs: one request of each of 64 conversations of the 3-bit run and of the NVFP4 run (fixed seed),
context at most 24,576 tokens, up to 256 consecutive output tokens scored. usage: pick.py OUT.jsonl"""
import json, os, random, sys
h = os.path.expanduser; rng = random.Random(20261230); out = open(sys.argv[1], "w"); n = pos = ctx = 0
for arm, run in (("A", "r29_cand"), ("N", "r29_nv")):
    groups, head = [], None  # attempts ran one after another; a prompt that does not extend the current first prompt starts a new conversation
    for l in open(h(f"~/taskbench/runs/{run}/requests.jsonl")):
        if '"request_end"' not in l: continue
        d = json.loads(l)["data"]; p, t = d.get("prompt"), d.get("tokens")
        if not isinstance(p, list) or not isinstance(t, list): continue
        if head is None or len(p) <= len(head) or p[:len(head)] != head: head = p; groups.append([])
        hi = min(len(t), 24576 - len(p))
        if hi < 64: continue
        a = rng.randrange(0, max(1, hi - 256 + 1)); b = min(hi, a + 256)
        groups[-1].append((p + t[:b], len(p) + a))
    groups = [x for x in groups if x]; print(arm, "conversations", len(groups)); rng.shuffle(groups)
    for i, k in enumerate(groups[:64]):
        ids, first = rng.choice(k)
        out.write(json.dumps({"item": f"{arm}{i:03d}", "ids": ids, "first": first}) + "\n"); n += 1; pos += len(ids) - first; ctx += len(ids)
print("sequences", n, "scored positions", pos, "tokens", ctx)

#!/usr/bin/env python3
"""One conversation of at least <tokens> prompt tokens: a cold prompt, then a follow-up on it. Must complete, the follow-up from the cached prefix.
usage: one.py <host> <port> <out.jsonl> <tokens>"""
import json, random, sys
from m1 import SYS, ask, source

host, port, out, want = sys.argv[1], int(sys.argv[2]), sys.argv[3], int(sys.argv[4])
src, r = source(), random.Random(want)
chars, rows = int(want * 1.03 * 3.4), []
for _ in range(4):   # characters a token differ by text: until the prompt is long enough, at most 8% over
    a = r.randrange(len(src) - chars)
    msgs = [{"role": "system", "content": SYS}, {"role": "user", "content": "The files so far:\n" + src[a : a + chars]}]
    d, t = ask(host, port, msgs, 300, 1)
    rows.append(d)
    if d["status"] != 200 or want <= d["prompt"] <= 1.08 * want:
        break
    chars = int(chars * 1.03 * want / d["prompt"])
if d["status"] == 200:
    d2, _ = ask(host, port, msgs + [{"role": "assistant", "content": t}, {"role": "user", "content": "Output of the command:\n" + src[:6000]}], 300, 2)
    rows.append(d2)
open(out, "w").writelines(json.dumps(x) + "\n" for x in rows)
ok = len(rows) > 1 and all(x["status"] == 200 and x["finish"] for x in rows) and rows[-2]["prompt"] >= want and rows[-1]["cached"] >= want
for x in rows:
    print(x["status"], x.get("prompt"), "cached", x.get("cached"), "out", x.get("out"), x.get("finish"), "first token %.0f ms" % (1e3 * (x["first"] - x["t0"])) if x.get("first") else x.get("error"))
print("PASS" if ok else "FAIL")
sys.exit(not ok)

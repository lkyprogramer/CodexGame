#!/usr/bin/env python3
"""pfx_http.py run <port> <text file> <out.json>: the 12-turn conversation of rules_pfx.txt. pfx_http.py cmp <off1> <on1> <on2> <off2>: its rules 3 and 4."""
import http.client, json, sys, time
ADD = [160, 9000, 400, 36000, 2400, 200, 14000, 800, 6000, 24000, 300]  # characters added before turns 2..12
def turn(port, msgs):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=900); t0 = time.monotonic(); first = last = None; text, think, usage = "", "", None
    c.request("POST", "/v1/chat/completions", json.dumps({"model": "m", "messages": msgs, "max_tokens": 400, "temperature": 1.0, "top_p": 1.0, "seed": 11, "stream": True, "stream_options": {"include_usage": True}}), {"Content-Type": "application/json"})
    r = c.getresponse()
    if r.status != 200: raise SystemExit(f"HTTP {r.status} {r.read()[:300]}")
    for line in r:
        if not line.startswith(b"data: ") or line.strip() == b"data: [DONE]": continue
        d = json.loads(line[6:]); usage = d.get("usage") or usage
        for ch in d.get("choices", []):
            x = ch["delta"]; a, b = x.get("content") or "", x.get("reasoning_content") or x.get("reasoning") or ""
            if a or b: last = time.monotonic(); first = first or last
            text += a; think += b
    c.close()
    return {"text": text, "think": think, "prompt": usage["prompt_tokens"], "out": usage["completion_tokens"], "cached": usage["prompt_tokens_details"]["cached_tokens"], "ttft": first - t0, "decode": last - first}
def run(port, src, out):
    s = open(src, encoding="utf-8", errors="replace").read(); at = 110_000; msgs = [{"role": "user", "content": s[:at] + "\n\nList the main parts of this text."}]; res = []
    turn(port, [{"role": "user", "content": "Say hello."}])  # not counted
    for i in range(12):
        r = turn(port, msgs); res.append(r)
        if i < 11:
            m = {"role": "assistant", "content": r["text"]}
            if r["think"]: m["reasoning_content"] = r["think"]
            msgs += [m, {"role": "user", "content": s[at:at + ADD[i]] + "\n\nWhat does this add?"}]; at += ADD[i]
    json.dump(res, open(out, "w"))
def cmp(*f):
    a = [json.load(open(x)) for x in f]; ok = True; names = ("off1", "on1", "on2", "off2")
    for n, r in zip(names[1:], a[1:]):
        same = sum(x["text"] == y["text"] and x["think"] == y["think"] and x["prompt"] == y["prompt"] for x, y in zip(a[0], r)); ok &= same == 12 == len(r); print(f"{n}: answers the same as off1 in {same} of 12")
    for n, r in zip(names, a):
        c = [x["cached"] for x in r]; w = [0] + [max(0, x["prompt"] - 2048) for x in r[:-1]]; good = all(x == 0 for x in c) if "off" in n else all(x >= y for x, y in zip(c, w)); ok &= good; print(n, "cached", c, "as wanted" if good else "NOT as wanted")
    d = [sum(x["decode"] for x in r) for r in a]; t = [sum(x["ttft"] for x in r[1:]) for r in a]
    self_ = d[3] / d[0], d[2] / d[1]; ratio = (d[1] + d[2]) / (d[0] + d[3])
    print("prompt", [x["prompt"] for x in a[0]]); print("out", sum(x["out"] for x in a[0]), "decode s", [round(x, 2) for x in d], "off/off %.4f on/on %.4f on/off %.4f" % (*self_, ratio))
    print("time to first token, turns 2-12, s:", [round(x, 2) for x in t]); drift = any(not .99 <= x <= 1.01 for x in self_)
    print("RULE 3", "met" if ok else "MISSED"); print("RULE 4", "drift: run again" if drift else "met" if ratio <= 1.01 else "MISSED"); sys.exit(0 if ok and not drift and ratio <= 1.01 else 5 if drift else 1)
if sys.argv[1] == "run": run(int(sys.argv[2]), *sys.argv[3:5])
else: cmp(*sys.argv[2:6])

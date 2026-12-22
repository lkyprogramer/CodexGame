#!/usr/bin/env python3
"""KV-1: the interleaved set sent by 6 clients at once (the engine's scheduler makes requests give way), every fifth client leaving
early (0.3 s to 3 s after its request); then a request of the longest conversation, twice: the same deltas. Prints counts only.
Usage: conc.py <mix.jsonl> <host> <port>"""
import http.client, json, os, queue, random, sys, threading, time
sys.path.insert(0, os.path.expanduser("~/inkling-lab-v3/scratch/v2"))
import q4_v2_487_replay as rp
H, P = sys.argv[2], int(sys.argv[3])
X = [json.loads(l) for l in open(sys.argv[1])]
q, res, lock = queue.Queue(), [], threading.Lock()
for x in X:
    q.put(x)


def post(x, leave):
    hd = {"Content-Type": "application/json"}
    if x.get("priority"):
        hd["x-astral-priority"] = x["priority"]
    c = http.client.HTTPConnection(H, P, timeout=600)
    c.request("POST", x["path"], json.dumps(dict(x["body"], seed=7000 + x["i"])), hd)
    if leave:
        time.sleep(leave)
        c.close()
        return "left", None
    r = c.getresponse()
    raw = r.read()
    c.close()
    dh, finish, usage = rp.deltas(raw)
    return ("ok" if r.status == 200 and finish and b'"error"' not in raw[-400:] else "bad %d %s" % (r.status, finish)), dh


def work(k):
    rnd = random.Random(k)
    while True:
        try:
            x = q.get_nowait()
        except queue.Empty:
            return
        try:
            s, _ = post(x, rnd.uniform(0.3, 3.0) if x["i"] % 5 == 3 else None)
        except Exception as e:
            s = "exception " + type(e).__name__
        with lock:
            res.append(s)


th = [threading.Thread(target=work, args=(k,)) for k in range(6)]
[t.start() for t in th]
[t.join() for t in th]
last = [x for x in X if x["priority"] is None][-1]
a, b = post(last, None), post(last, None)
n = {s: res.count(s) for s in sorted(set(res))}
ok = set(n) <= {"ok", "left"} and a[0] == b[0] == "ok" and a[1] == b[1]
print(("PASS" if ok else "FAIL"), "concurrent", n, "repeat", a[0], b[0], "same" if a[1] == b[1] else "different")
sys.exit(0 if ok else 1)

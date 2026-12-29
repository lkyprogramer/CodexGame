#!/usr/bin/env python3
"""M1: m0.py with fixed histories. A session alone writes its answers to <texts>/<size>_<session>.json; every later run sends those back instead of its own, so all arms get the same prompts.
Two or three long sessions side by side, against each one alone. Text from the Python standard library; nothing private.

  run <host> <port> <out.jsonl> <contexts, e.g. 129,129,129> [first session number]    each session: one cold prompt, then, once all have theirs, 12 steps
        of a tool output of about 2,000 tokens and an answer of 160 to 400, the model's own answers sent back, 0.2 to 0.6 s between steps
  sum <dir> <candidate prefix>      the figures of rules.txt
A session's text, limits and seeds depend only on its number and size, so alone and in company it gets the same requests, up to its own answers.
"""
import glob, http.client, json, os, random, sys, threading, time

TEXTS = os.environ.get("TEXTS", "")

START, STEPS = {64: 50000, 100: 92000, 129: 115000, 170: 142000}, 12
SYS = "You are a coding agent. After each command output, say in plain prose, in at least 350 words, what the code does, what looks risky and what you would run next."


def source():
    fs = [f for f in sorted(glob.glob("/usr/lib/python3*/**/*.py", recursive=True)) if not any(x in f for x in ("/encodings/", "/test", "idlelib", "pydoc_data", "-packages"))]
    return "".join(open(f, errors="replace").read() for f in fs)


def ask(host, port, msgs, n, seed):
    b = {"model": "openclaw/Qwen4-35B-A3B", "messages": msgs, "max_tokens": n, "seed": seed, "enable_thinking": False, "stream": True, "stream_options": {"include_usage": True}}
    c = http.client.HTTPConnection(host, port, timeout=1200)
    t0 = time.time()
    c.request("POST", "/v1/chat/completions", json.dumps(b), {"Content-Type": "application/json"})
    r = c.getresponse()
    txt, at, fin, use = [], [], None, {}
    if r.status != 200:
        return {"status": r.status, "error": r.read(300).decode(errors="replace")}, ""
    for l in iter(r.readline, b""):
        if not l.startswith(b"data: {"):
            continue
        d = json.loads(l[6:])
        use = d.get("usage") or use
        for h in d.get("choices", []):
            fin = h.get("finish_reason") or fin
            v = (h.get("delta") or {}).get("content")
            if v:
                txt.append(v)
                at.append(time.time())
    g = [b - a for a, b in zip(at, at[1:])]
    return {"status": 200, "t0": t0, "first": at[0] if at else None, "last": at[-1] if at else None, "finish": fin, "prompt": use.get("prompt_tokens"), "out": use.get("completion_tokens"),
            "cached": (use.get("prompt_tokens_details") or {}).get("cached_tokens"), "gaps": [round(1e3 * x, 1) for x in g]}, "".join(txt)


def run(host, port, out, sizes, first="0"):
    src, sizes, port = source(), [int(x) for x in sizes.split(",")], int(port)
    rows, lock, gate = [], threading.Lock(), threading.Barrier(len(sizes))

    def session(k, size):
        r = random.Random(1000 * size + k)
        cut = lambda n: (lambda a: src[a : a + n])(r.randrange(len(src) - n))
        d, _ = ask(host, port, [{"role": "user", "content": "%d %d\n" % (size, k) + src[r.randrange(1000000) :][:40000]}], 1, 1)
        rate = 40000 / d["prompt"]  # characters a token
        msgs = [{"role": "system", "content": SYS}, {"role": "user", "content": "Session %d of %dK. The files so far:\n" % (k, size) + cut(int(START[size] * rate))}]
        known = "%s/%d_%d.json" % (TEXTS, size, k)
        fixed, said = json.load(open(known)) if os.path.exists(known) else None, []
        for s in range(STEPS + 1):
            n = r.randrange(160, 401)
            d, a = ask(host, port, msgs, n, 100 * k + s)
            with lock:
                rows.append(dict(d, session=k, size=size, step=s, limit=n))
            if d["status"] != 200:
                gate.abort()
                return
            said.append(a)
            a = fixed[s] if fixed else a
            msgs += [{"role": "assistant", "content": a}, {"role": "user", "content": "Output of the command:\n" + cut(int(r.randrange(1500, 2501) * rate))}]
            if s == 0:
                gate.wait()
            time.sleep(r.uniform(0.2, 0.6))
        if not fixed:
            json.dump(said, open(known, "w"))

    th = [threading.Thread(target=session, args=(int(first) + j, x)) for j, x in enumerate(sizes)]
    for t in th:
        t.start()
        time.sleep(0.3)
    [t.join() for t in th]
    with open(out, "w") as f:
        f.writelines(json.dumps(x) + "\n" for x in sorted(rows, key=lambda x: (x["session"], x["step"])))
    bad = sum(x["status"] != 200 or not x["finish"] for x in rows) + len(sizes) * (STEPS + 1) - len(rows)
    print("sessions %d requests %d bad %d" % (len(sizes), len(rows), bad))
    sys.exit(bool(bad))


def q(v, f):
    v = sorted(v)
    return v[min(len(v) - 1, int(f * len(v)))] if v else float("nan")


def summary(d, pre):
    load = lambda p: [json.loads(l) for l in open(p)]
    rate = lambda X: sum(x["out"] - 1 for x in X) / max(1e-9, sum(x["last"] - x["first"] for x in X))
    solo = {}
    for p in glob.glob(f"{d}/{pre}s*_m0.jsonl"):
        for x in load(p):
            solo.setdefault((x["size"], x["session"]), []).append(x)
    for p in sorted(glob.glob(f"{d}/{pre}*_m0.jsonl")):
        X = load(p)
        n = len({x["session"] for x in X})
        end = min(max(x["last"] for x in X if x["session"] == k) for k in {x["session"] for x in X})
        W = [x for x in X if x["step"] and x["last"] <= end]  # while all of them were at work
        gaps = [g for x in W for g in x["gaps"]]
        ttft = [x["first"] - x["t0"] for x in W if x["cached"] and x["cached"] > 0.8 * x["prompt"]]
        name = os.path.basename(p)[: -len("_m0.jsonl")]
        ev = [x["data"] for x in map(json.loads, open(f"{d}/{name}_m0_requests.jsonl")) if x.get("event") == "request_end" and x["data"].get("prompt_tokens", 0) > 30000]
        free = min(int(l) for l in open(f"{d}/{name}_free.txt") if l.strip().isdigit())
        print("%s: sessions %d, steps counted %d of %d, prompts %d to %d" % (name, n, len(W), len(X) - n, min(x["prompt"] for x in W), max(x["prompt"] for x in W)))
        for k in sorted({x["session"] for x in X}):
            w = [x for x in W if x["session"] == k]
            s = [y for y in solo.get((w[0]["size"], k), []) if y["step"] in {x["step"] for x in w}]
            print("   session %d %dK: %.1f tok/s%s" % (k, w[0]["size"], rate(w), "" if n == 1 or not s else ", %.3f of alone (%.1f)" % (rate(w) / rate(s), rate(s))))
        print("   first token with the prefix reused: n %d p50 %.0f p90 %.0f max %.0f ms; not reused %d" % (len(ttft), 1e3 * q(ttft, 0.5), 1e3 * q(ttft, 0.9), 1e3 * max(ttft, default=0), len(W) - len(ttft)))
        print("   between two pieces of an answer: p50 %.1f p99 %.0f p99.9 %.0f max %.0f ms; over 400 ms %d" % (q(gaps, 0.5), q(gaps, 0.99), q(gaps, 0.999), max(gaps, default=0), sum(g > 400 for g in gaps)))
        print("   suspended %d times, %.0f ms; park %s; sessions at once %d; least free %d MiB; cold prompts %s s" % (sum(x["aside"][0] for x in ev), sum(x["aside"][1] for x in ev),
              {k: sum(x["park"] == k for x in ev) for k in sorted({str(x["park"]) for x in ev})}, max(x["sessions"] for x in ev), free, [round(x["first"] - x["t0"], 1) for x in X if x["step"] == 0]))


if __name__ == "__main__":
    {"run": run, "sum": summary}[sys.argv[1]](*sys.argv[2:])

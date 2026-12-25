#!/usr/bin/env python3
"""Task bench, step 5: replays recorded tasks with every prompt and every output length fixed, so that only the model's time can differ. On the 4090.
  tb_replay.py build <run dir> <records.jsonl> <set.jsonl> [--public]    one solved attempt of each task (the one with the median model time), its requests in order; --public leaves the private tasks out
  tb_replay.py run <set.jsonl> <port> <out.jsonl> [--seed S]             sends them, a task at a time; ignore_eos and max_tokens hold the output at the recorded length
  tb_replay.py cmp <a.jsonl,a2.jsonl> <b.jsonl,b2.jsonl> <set.jsonl>     ratio b/a of the model time, per task and in all, 95% interval from a bootstrap over tasks; seconds a task with the recorded tool time
The next prompt holds the recorded answer, not the replayed one, so the engine prefills each answer once more than in the live run (in every arm alike)."""
import collections, glob, http.client, json, os, random, statistics as st, sys, time
sys.path.insert(0, os.path.expanduser("~/inkling-lab-v3/scratch/v2"))


def build(run, recs, dst, public):
    import capture_gw as cg
    by = collections.defaultdict(list)
    for r in map(json.loads, open(recs)):
        if r["ok"] and not r["timeout"] and not (public and r["task"].startswith("j-")):
            by[r["task"]].append(r)
    times = {(r["task"], r["think"], r["rep"]): r for r in map(json.loads, open(run + "/runs.jsonl")) if r["arm"] == "qwen"}
    caps = []
    for d in sorted(glob.glob(run + "/qwen/serve.*/capture")):
        b = cg.load_blobs(d)
        caps += [(x, b) for x in cg.records(d) if x.get("status") == 200 and "request" in x and "times" in x]
    n = 0
    with open(dst, "w") as f:
        for t in sorted(by):
            v = sorted(by[t], key=lambda r: r["model_s"])
            r = v[(len(v) - 1) // 2]
            w = times[t, r["think_level"], r["rep"]]
            q = sorted((x for x in caps if w["t0"] <= x[0]["ts"] <= w["t1"]), key=lambda x: x[0]["ts"])
            for k, (x, b) in enumerate(q):
                body = cg.restore(x, b)
                u = x["reply"]["usage"]
                body = {a: c for a, c in body.items() if a not in ("max_tokens", "max_completion_tokens", "stop")}
                body.update(max_tokens=u["completion_tokens"], ignore_eos=True)
                f.write(json.dumps({"i": n, "task": t, "k": k, "path": x.get("path", "/v1/chat/completions"), "out": u["completion_tokens"], "prompt": u["prompt_tokens"], "other_s": r["wall_s"] - r["model_s"], "body": body}) + "\n")
                n += 1
    print("tasks %d requests %d" % (len(by), n))


def run(src, port, dst, seed):
    with open(dst, "w") as o:
        for x in map(json.loads, open(src)):
            b = dict(x["body"], seed=seed + x["i"])
            t = time.perf_counter()
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=1800)
            c.request("POST", x["path"], json.dumps(b), {"Content-Type": "application/json", "User-Agent": "tb-replay"})
            r = c.getresponse()
            first, last, raw = None, None, b""
            for l in r:
                if first is None and (b'"reasoning_content"' in l or b'"content":"' in l and b'"content":""' not in l):
                    first = time.perf_counter() - t
                if b'"usage"' in l:
                    last = l
                raw = l if l.strip() else raw
            u = {}
            if last:
                try:
                    u = json.loads(last.decode().removeprefix("data: ")).get("usage") or {}
                except ValueError:
                    pass
            o.write(json.dumps({"i": x["i"], "task": x["task"], "status": r.status, "s": round(time.perf_counter() - t, 4), "first_s": first and round(first, 4), "out": u.get("completion_tokens"), "cached": (u.get("prompt_tokens_details") or {}).get("cached_tokens"), "want": x["out"]}) + "\n")
            o.flush()


def cmp_(a, b, src):
    other = {x["task"]: x["other_s"] for x in map(json.loads, open(src))}

    def load(fs):
        r = collections.defaultdict(lambda: collections.defaultdict(float))
        bad = 0
        for i, f in enumerate(fs.split(",")):
            for x in map(json.loads, open(f)):
                bad += x["status"] != 200 or x["out"] != x["want"]
                r[x["task"]][i] += x["s"]
        return {t: st.mean(v.values()) for t, v in r.items()}, bad
    (A, ba), (B, bb) = load(a), load(b)
    T = sorted(set(A) & set(B))
    rnd = random.Random(1)
    tot = lambda ts: sum(B[t] for t in ts) / sum(A[t] for t in ts)
    bs = sorted(tot([rnd.choice(T) for _ in T]) for _ in range(10000))
    print("tasks %d; requests with another length or status: a %d b %d" % (len(T), ba, bb))
    print("model time b/a %.4f [%.4f, %.4f]; median task %.4f" % (tot(T), bs[250], bs[9750], st.median(B[t] / A[t] for t in T)))
    wa, wb = (sum(m[t] + other[t] for t in T) / len(T) for m in (A, B))
    print("a task: model %.2f -> %.2f s; with the recorded tool time %.2f -> %.2f s (%.2f%%)" % (sum(A[t] for t in T) / len(T), sum(B[t] for t in T) / len(T), wa, wb, 100 * (wb / wa - 1)))
    for g in "acjst":
        ts = [t for t in T if t[0] == g]
        if ts:
            print("  %s tasks %2d  %.4f" % (g, len(ts), tot(ts)))


m, a = sys.argv[1], sys.argv[2:]
if m == "build":
    build(a[0], a[1], a[2], "--public" in a)
elif m == "run":
    run(a[0], int(a[1]), a[2], int(a[a.index("--seed") + 1]) if "--seed" in a else 517000)
elif m == "cmp":
    cmp_(*a[:3])

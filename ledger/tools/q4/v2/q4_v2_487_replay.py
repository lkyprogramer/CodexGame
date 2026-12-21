#!/usr/bin/env python3
"""V2 (v3.0.487) Pi replay set for the fixed-seed server gate. Runs on the 4090 only: request bodies stay there (AGENTS.md).

  build <capture root> <t0> <t1> <out.jsonl>
      every successful pi request the capture gateway stored with t0 <= ts < t1, restored byte for byte by capture_gw.restore,
      in arrival order; one line {"i", "path", "priority", "body"}; prints counts.
  run <set.jsonl> <base url> <out.jsonl> [--first N] [--seed S]
      sends the bodies in order with "seed": S + i (the engine's counter-based sampler then draws the same numbers for the same
      position), streamed as the client asked, and records per request the HTTP status, wall seconds, finish reason, usage and
      the sha256 of the streamed deltas (reasoning, content, tool-call names and arguments, in order). Two arms that produce the
      same tokens give the same hashes; their server time comes from each server's request log.
  same <a.jsonl> <b.jsonl>
      how many requests produced the same deltas.
"""
import collections, hashlib, http.client, json, os, sys, time, urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import capture_gw as cg


def build(root, t0, t1, out):
    blobs = cg.load_blobs(root)
    n, effort, prio, skipped = 0, collections.Counter(), collections.Counter(), collections.Counter()
    with open(out, "w") as f:
        for r in cg.records(root):
            if not (t0 <= r.get("ts", 0) < t1):
                continue
            ua = r.get("headers", {}).get("user-agent", "")
            if r.get("status") != 200 or not ua.startswith("pi") or "request" not in r:
                skipped[(r.get("status"), ua[:12])] += 1
                continue
            body = cg.restore(r, blobs)
            if cg.sha(cg.canon(body)) != r["body_sha256"] and r.get("exact"):
                skipped["restore mismatch"] += 1
                continue
            p = r.get("headers", {}).get("x-astral-priority")
            f.write(json.dumps({"i": n, "path": r["path"], "priority": p, "body": body}) + "\n")
            effort[body.get("reasoning_effort")] += 1
            prio[p] += 1
            n += 1
    print("requests %d; reasoning_effort %s; priority %s; skipped %s" % (n, dict(effort), dict(prio), dict(skipped)))


def deltas(raw):
    h, finish, usage = hashlib.sha256(), None, None
    for line in raw.split(b"\n"):
        if not line.startswith(b"data: ") or line.strip() == b"data: [DONE]":
            continue
        try:
            ev = json.loads(line[6:])
        except ValueError:
            continue
        usage = ev.get("usage") or usage
        for ch in ev.get("choices") or []:
            d = ch.get("delta") or ch.get("message") or {}
            for k in ("reasoning_content", "reasoning", "content"):
                if d.get(k):
                    h.update(k.encode() + b"\0" + d[k].encode() + b"\0")
            for tc in d.get("tool_calls") or []:
                fn = tc.get("function") or {}
                h.update(b"tool\0" + json.dumps([tc.get("index"), fn.get("name"), fn.get("arguments")]).encode() + b"\0")
            finish = ch.get("finish_reason") or finish
    return h.hexdigest(), finish, usage


def run(path, base, out, first, seed):
    u = urllib.parse.urlparse(base)
    with open(path) as f, open(out, "w") as o:
        for line in f:
            x = json.loads(line)
            if first is not None and x["i"] >= first:
                break
            body = dict(x["body"], seed=seed + x["i"])
            hd = {"Content-Type": "application/json", "User-Agent": "v2-replay"}
            if x.get("priority"):
                hd["x-astral-priority"] = x["priority"]
            t = time.time()
            c = http.client.HTTPConnection(u.hostname, u.port, timeout=3600)
            c.request("POST", x["path"], json.dumps(body), hd)
            r = c.getresponse()
            raw = r.read()
            c.close()
            dh, finish, usage = deltas(raw) if body.get("stream") else (hashlib.sha256(raw).hexdigest(), None, None)
            o.write(json.dumps({"i": x["i"], "status": r.status, "wall": round(time.time() - t, 3), "finish": finish, "usage": usage, "deltas": dh}) + "\n")
            o.flush()


def same(a, b):
    ra = {x["i"]: x for x in map(json.loads, open(a))}
    rb = {x["i"]: x for x in map(json.loads, open(b))}
    both = sorted(set(ra) & set(rb))
    eq = [i for i in both if ra[i]["deltas"] == rb[i]["deltas"] and ra[i]["status"] == rb[i]["status"] == 200]
    print("requests %d, same deltas %d, differing %s" % (len(both), len(eq), [i for i in both if i not in eq][:20]))


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[0] == "build":
        build(a[1], float(a[2]), float(a[3]), a[4])
    elif a[0] == "run":
        opt = dict(zip(a[4::2], a[5::2]))
        run(a[1], a[2], a[3], int(opt["--first"]) if "--first" in opt else None, int(opt.get("--seed", 487000)))
    elif a[0] == "same":
        same(a[1], a[2])

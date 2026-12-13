#!/usr/bin/env python3
"""E-phase evaluation runner (v3.0.423): sends evalset.py items to an OpenAI-compatible chat endpoint (astral serve-qwen4,
no key) one at a time and grades the replies with evalset.grade.

usage: evalset_run.py URL ITEMS.jsonl OUT.jsonl [--mode greedy|think] [--max-tokens N] [--limit N]
  greedy  reasoning_effort off, temperature 0 (deterministic: paired comparisons between server builds)
  think   reasoning_effort high, temperature 1.0, top_p 0.95, top_k 20, seed from the item id (the model card's sampling)
Resumes: ids already in OUT are skipped. Each line: id, family, depth, seed, mode, status, grade, finish, completion and prompt
tokens, secs, content_sha (sha256 of the reply), tail (its last 200 characters). Prints a pass/fail/unknown table per task and
depth at the end.
"""
import hashlib, http.client, json, os, sys, time, urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import evalset  # noqa: E402


def post(url, body, timeout):
    u = urllib.parse.urlparse(url)
    c = http.client.HTTPConnection(u.hostname, u.port, timeout=timeout)
    c.request("POST", "/v1/chat/completions", json.dumps(body), {"Content-Type": "application/json"})
    r = c.getresponse()
    data = r.read()
    c.close()
    return r.status, data


def main(argv):
    if len(argv) < 3:
        raise SystemExit(__doc__)
    url, items_path, out_path = argv[:3]
    mode, max_tokens, limit = "greedy", 4096, None
    rest = argv[3:]
    while rest:
        if rest[0] == "--mode":
            mode = rest[1]
        elif rest[0] == "--max-tokens":
            max_tokens = int(rest[1])
        elif rest[0] == "--limit":
            limit = int(rest[1])
        else:
            raise SystemExit("unknown option " + rest[0])
        rest = rest[2:]
    if mode not in ("greedy", "think"):
        raise SystemExit("mode greedy or think")
    items = [json.loads(l) for l in open(items_path, encoding="utf-8") if l.strip()]
    done = set()
    if os.path.exists(out_path):
        done = {json.loads(l)["id"] for l in open(out_path, encoding="utf-8") if l.strip()}
    todo = [it for it in items if it["id"] not in done][:limit]
    with open(out_path, "a", encoding="utf-8") as out:
        for it in todo:
            body = {"model": "qwen4", "messages": [{"role": "user", "content": it["prompt"]}], "max_tokens": max_tokens}
            if mode == "think":
                body.update(reasoning_effort="high", temperature=1.0, top_p=0.95, top_k=20,
                            seed=int(hashlib.sha256(it["id"].encode()).hexdigest()[:8], 16) % 1000000007)
            else:
                body.update(reasoning_effort="off", temperature=0)
            t0 = time.time()
            try:
                status, data = post(url, body, 3600)
                resp = json.loads(data) if status == 200 else None
            except (OSError, ValueError) as e:
                status, resp, data = -1, None, str(e).encode()
            secs = time.time() - t0
            text, finish, usage = "", None, {}
            if resp:
                ch = resp["choices"][0]
                text = ch["message"].get("content") or ""
                finish = ch.get("finish_reason")
                usage = resp.get("usage") or {}
            grade = evalset.grade(it, text) if status == 200 else "error"
            rec = {"id": it["id"], "family": it["family"], "task": it["meta"].get("task", it["family"]), "depth": it["depth"],
                   "seed": it["seed"], "mode": mode, "status": status, "grade": grade, "finish": finish,
                   "completion_tokens": usage.get("completion_tokens"), "prompt_tokens": usage.get("prompt_tokens"),
                   "secs": round(secs, 3), "content_sha": hashlib.sha256(text.encode()).hexdigest()[:16], "tail": text[-200:]}
            if status != 200:
                rec["error"] = data[:300].decode("utf-8", "replace")
            out.write(json.dumps(rec, ensure_ascii=False) + "\n")
            out.flush()
    recs = [json.loads(l) for l in open(out_path, encoding="utf-8") if l.strip()]
    tab = {}
    for r in recs:
        k = (r["task"], r["depth"])
        tab.setdefault(k, {"pass": 0, "fail": 0, "unknown": 0, "error": 0})[r["grade"]] += 1
    print("%-8s %5s %5s %5s %5s %5s %6s" % ("task", "depth", "n", "pass", "fail", "unk", "rate"))
    for (t, d), v in sorted(tab.items()):
        n = sum(v.values())
        print("%-8s %5d %5d %5d %5d %5d %6.2f" % (t, d, n, v["pass"], v["fail"], v["unknown"], v["pass"] / n if n else 0))


if __name__ == "__main__":
    main(sys.argv[1:])

#!/usr/bin/env python3
"""E-phase evaluation runner (v3.0.423): sends evalset.py items to an OpenAI-compatible chat endpoint (astral serve-qwen4,
no key) one at a time and grades the replies with evalset.grade.

usage: evalset_run.py URL ITEMS.jsonl OUT.jsonl [--mode greedy|think|nothink|direct] [--effort E] [--rep R] [--max-tokens N] [--limit N]
  greedy  reasoning_effort off, temperature 0 (deterministic: paired comparisons between server builds)
  think   reasoning_effort high (--effort: xhigh, high or low), temperature 1.0, top_p 0.95, top_k 20, seed from the item id
          (the model card's sampling)
  nothink reasoning_effort off, temperature 0.7, top_p 0.8, top_k 20 (the card's non-thinking sampling), seed from the item id
  direct  reasoning_effort off, temperature 0, and DIRECT appended to the prompt (answer only: no visible working), so the
          answer must come from the forward passes alone (Q1 capability controls); use a small --max-tokens (96)
  --rep R (Q0, v3.0.450): replicate R of a sampled mode; R = 0 keeps the original seed, R > 0 hashes "id|rR"
Resumes: ids already in OUT are skipped. Each line: id, family, depth, seed, mode, status, grade, finish, completion and prompt
tokens, secs, content_sha (sha256 of the reply), tail (its last 200 characters). Prints a pass/fail/unknown table per task and
depth at the end.
"""
import hashlib, http.client, json, os, sys, time, urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import evalset  # noqa: E402

DIRECT = "\nReply with the ANSWER line only, with no explanation or working before it."


def dup_frac(text):
    """Share of non-empty lines (stripped, 20+ chars) that repeat an earlier line: tells repetition loops from long work."""
    seen, dup, n = set(), 0, 0
    for line in text.split("\n"):
        s = line.strip()
        if len(s) < 20:
            continue
        n += 1
        dup += s in seen
        seen.add(s)
    return round(dup / n, 3) if n else 0.0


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
    mode, max_tokens, limit, effort, rep = "greedy", 4096, None, "high", 0
    rest = argv[3:]
    while rest:
        if rest[0] == "--mode":
            mode = rest[1]
        elif rest[0] == "--max-tokens":
            max_tokens = int(rest[1])
        elif rest[0] == "--limit":
            limit = int(rest[1])
        elif rest[0] == "--effort":
            effort = rest[1]
        elif rest[0] == "--rep":
            rep = int(rest[1])
        else:
            raise SystemExit("unknown option " + rest[0])
        rest = rest[2:]
    if mode not in ("greedy", "think", "nothink", "direct") or effort not in ("xhigh", "high", "low") or rep < 0:
        raise SystemExit("mode greedy, think, nothink or direct; effort xhigh, high or low; rep >= 0")
    items = [json.loads(l) for l in open(items_path, encoding="utf-8") if l.strip()]
    done = set()
    if os.path.exists(out_path):
        done = {json.loads(l)["id"] for l in open(out_path, encoding="utf-8") if l.strip()}
    todo = [it for it in items if it["id"] not in done][:limit]
    with open(out_path, "a", encoding="utf-8") as out:
        for it in todo:
            prompt = it["prompt"] + DIRECT if mode == "direct" else it["prompt"]
            body = {"model": "qwen4", "messages": [{"role": "user", "content": prompt}], "max_tokens": max_tokens}
            key = it["id"] if rep == 0 else "%s|r%d" % (it["id"], rep)
            seed = int(hashlib.sha256(key.encode()).hexdigest()[:8], 16) % 1000000007
            if mode == "think":
                body.update(reasoning_effort=effort, temperature=1.0, top_p=0.95, top_k=20, seed=seed)
            elif mode == "direct":
                body.update(reasoning_effort="off", temperature=0)
            elif mode == "nothink":
                body.update(reasoning_effort="off", temperature=0.7, top_p=0.8, top_k=20, seed=seed)
            else:
                body.update(reasoning_effort="off", temperature=0)
            t0 = time.time()
            try:
                status, data = post(url, body, 3600)
                resp = json.loads(data) if status == 200 else None
            except (OSError, ValueError) as e:
                status, resp, data = -1, None, str(e).encode()
            secs = time.time() - t0
            text, finish, usage, rtext = "", None, {}, ""
            if resp:
                ch = resp["choices"][0]
                text = ch["message"].get("content") or ""
                rtext = ch["message"].get("reasoning_content") or ""
                finish = ch.get("finish_reason")
                usage = resp.get("usage") or {}
            grade = evalset.grade(it, text) if status == 200 else "error"
            rec = {"id": it["id"], "family": it["family"], "task": it["meta"].get("task", it["family"]), "depth": it["depth"],
                   "seed": it["seed"], "mode": mode if mode != "think" or effort == "high" else "think-" + effort, "rep": rep, "status": status, "grade": grade, "finish": finish,
                   "completion_tokens": usage.get("completion_tokens"), "prompt_tokens": usage.get("prompt_tokens"),
                   "secs": round(secs, 3), "reasoning_chars": len(rtext), "dup_lines": dup_frac(rtext + "\n" + text), "content_sha": hashlib.sha256(text.encode()).hexdigest()[:16], "tail": text[-200:]}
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

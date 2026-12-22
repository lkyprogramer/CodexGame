#!/usr/bin/env python3
"""KV-2: conversations of the Pi replay set run side by side, each request compared with the same one run alone.

  build <replay_set.jsonl> <out.jsonl>          the conversations with at least 2 requests, thinned to at most 6 each (the last one kept),
        answers of up to 320 tokens; the longest conversation interactive, the others background. On the 4090 only: bodies stay there.
  run <set.jsonl> <host> <port> <out.jsonl> <n>   n clients, each running one conversation at a time from its first request to its last
        (client 0 starts with the interactive one); n = 1: one conversation after another, the reference. Writes per request only a
        hash of its deltas, its finish, token counts and times.
  cut <set.jsonl> <host> <port> <out.jsonl> <n>   as run, beside a client that keeps sending requests and going away after 0.02 to 1.6 s
  big <set.jsonl> <out.jsonl>   from build's set: a main conversation of about 200,000 tokens and two background ones of 8,000 to 32,000
  follow <set.jsonl> <big.jsonl> <host> <port> <out.jsonl> <run.jsonl> ...   the solo references: every conversation of those runs again, alone and with
        the same prefix reuse (where a prefill starts decides its launches, and so the last digits of everything after it)
  same <run.jsonl> <solo.jsonl> ...             every request the same deltas, finish and token counts as the solo one with the same reuse back to
        its conversation's start; exit 1 when one differs, has no such solo or did not finish
  moves <requests.jsonl> ...                    from the request logs: round time while states move against without, time between turns
  pairs <solo requests.jsonl> ... -- <requests.jsonl> ...   round time against the same rounds alone, while states move and otherwise
  speed <host> <port>                           one interactive request of 1,200 tokens alone, then beside 1, 2 and 3 background ones
"""
import collections, hashlib, http.client, json, os, queue, sys, threading, time
sys.path.insert(0, os.path.expanduser("~/inkling-lab-v3/scratch/v2"))
import q4_v2_487_replay as rp


def build(src, out):
    g = collections.OrderedDict()
    for l in open(src):
        x = json.loads(l)
        m = x["body"]["messages"]
        u = next(i for i, t in enumerate(m) if t["role"] == "user")
        g.setdefault(hashlib.sha256(json.dumps(m[:u + 1]).encode()).hexdigest(), []).append(x)
    size = lambda x: len(json.dumps(x["body"]["messages"]))
    g = {k: v for k, v in g.items() if len(v) >= 2}
    main = max(g, key=lambda k: size(g[k][-1]))
    n = 0
    with open(out, "w") as f:
        for c, (k, v) in enumerate(sorted(g.items(), key=lambda kv: kv[0] != main)):
            step = max(1, -(-len(v) // 6))
            for x in v[(len(v) - 1) % step::step]:
                b = dict(x["body"], max_completion_tokens=320, seed=9100 + n)
                f.write(json.dumps({"i": n, "c": c, "path": x["path"], "priority": None if k == main else "background", "body": b}) + "\n")
                n += 1
    print("requests %d of %d conversations" % (n, len(g)))


def big(src, out):
    """The owner's use: a main conversation of about 200,000 tokens (the interactive one's last three requests behind 34,000 more words) beside
    two background conversations of 8,000 to 32,000."""
    words = "time year people way day man thing woman life child world school state family student group country problem hand part place case week company system program question work number night point home water room mother area money story fact month lot right study book eye job word business issue side kind head house service friend father power hour game line end member law car city name team minute idea body back parent face level office door health person art war history party result change morning reason research girl guy moment air teacher force education".split()
    pad = "Notes, not needed for the task: " + " ".join(words[(i * i + 7 * i) % len(words)] for i in range(34000))
    s = [json.loads(l) for l in open(src)]
    pick = [x for x in s if x["c"] == 0][-3:] + [x for x in s if x["c"] == 1] + [x for x in s if x["c"] == 3][:3]
    with open(out, "w") as f:
        for x in pick:
            if x["c"] == 0:
                u = next(t for t in x["body"]["messages"] if t["role"] == "user")
                u["content"] = u["content"] + "\n\n" + pad if isinstance(u["content"], str) else u["content"] + [{"type": "text", "text": pad}]
            f.write(json.dumps(x) + "\n")
    print("big: requests %d" % len(pick))


def post(host, port, path, body, priority):
    hd = {"Content-Type": "application/json"}
    if priority:
        hd["x-astral-priority"] = priority
    c = http.client.HTTPConnection(host, port, timeout=900)
    t0 = time.time()
    c.request("POST", path, json.dumps(body), hd)
    r = c.getresponse()
    raw, first, last = [], None, None
    while True:
        l = r.readline()
        if not l:
            break
        raw.append(l)
        if l.startswith(b"data: {") and b'"delta"' in l and b'"role"' not in l:
            last = time.time()
            first = first or last
    c.close()
    dh, finish, usage = rp.deltas(b"".join(raw))
    return {"status": r.status, "deltas": dh, "finish": finish, "prompt": (usage or {}).get("prompt_tokens"), "out": (usage or {}).get("completion_tokens"),
            "cached": ((usage or {}).get("prompt_tokens_details") or {}).get("cached_tokens"), "t0": t0, "first": first, "last": last}


def leave(src, host, port, stop, count):
    """Requests whose client goes away: in the queue, in the prefill or in the decode."""
    s = [json.loads(l) for l in open(src)]
    k = 0
    while not stop.is_set():
        x = s[(7 * k + 3) % len(s)]
        body = dict(x["body"], seed=77000 + k)
        c = http.client.HTTPConnection(host, port, timeout=60)
        c.request("POST", x["path"], json.dumps(body), {"Content-Type": "application/json", "x-astral-priority": "background" if k % 3 else "interactive"})
        end = time.time() + (0.02, 0.15, 0.4, 0.9, 1.6)[k % 5]
        try:
            while time.time() < end:
                c.sock.settimeout(max(0.01, end - time.time()))
                if not c.sock.recv(4096):
                    break
        except OSError:
            pass
        c.sock.close()
        k += 1
        count[0] = k


def run(src, host, port, out, n, cut=False):
    n = int(n)
    convs = collections.OrderedDict()
    for x in map(json.loads, open(src)):
        convs.setdefault(x["c"], []).append(x)
    q, res, lock = queue.Queue(), [], threading.Lock()
    for v in convs.values():
        q.put(v)

    def work():
        while True:
            try:
                v = q.get_nowait()
            except queue.Empty:
                return
            for x in v:
                try:
                    d = post(host, int(port), x["path"], x["body"], x["priority"])
                except Exception as e:
                    d = {"status": type(e).__name__}
                with lock:
                    res.append(dict(d, i=x["i"], c=x["c"], main=x["priority"] is None))

    th = [threading.Thread(target=work) for _ in range(n)]
    t = time.time()
    for x in th:
        x.start()
        time.sleep(0.05)
    stop, count = threading.Event(), [0]
    if cut:
        lv = threading.Thread(target=leave, args=(src, host, int(port), stop, count))
        lv.start()
    [x.join() for x in th]
    if cut:
        stop.set()
        lv.join()
        print("requests given up: %d" % count[0])
    res.sort(key=lambda d: d["i"])
    with open(out, "w") as f:
        f.writelines(json.dumps(d) + "\n" for d in res)
    bad = [d["i"] for d in res if d["status"] != 200 or not d.get("finish")]
    print("%d clients: requests %d, not finished %s, %.1f s, tokens %d" % (n, len(res), bad, time.time() - t, sum(d.get("out") or 0 for d in res)))
    sys.exit(1 if bad else 0)


def lineage(rows):
    """Per request the prompt tokens it reused and, when it continued the one before it in its conversation, that one's: a state's last
    digits depend on the launches that made it, back to its start."""
    out, last = {}, {}
    for d in sorted(rows, key=lambda d: d["i"]):
        p = last.get(d["c"])
        n = d.get("cached")
        out[d["i"]] = (p[1] if p and n is not None and n >= p[0] else ()) + (n,)
        last[d["c"]] = (d.get("prompt") or 0, out[d["i"]])
    return out


def drop(host, port, x):
    c = http.client.HTTPConnection(host, port, timeout=60)
    c.request("POST", x["path"], json.dumps(dict(x["body"], messages=x["body"]["messages"] + [{"role": "user", "content": "word " * 9000}])), {"Content-Type": "application/json", "x-astral-priority": "background"})
    time.sleep(0.6)
    c.sock.close()
    time.sleep(1.0)


def follow(turns, bigset, host, port, out, *runs):
    """Alone, one client: every conversation again as each run had it, a request that did not continue the one before it after a request
    of another long conversation (which drops a short one)."""
    done = set()
    fill = [json.loads(l) for l in open(turns)]
    fill = [next(x for x in fill if x["c"] == c and len(json.dumps(x["body"]["messages"])) > 60000) for c in (1, 3)]
    n = miss = 0
    with open(out, "w") as f:
        for run in runs:
            kind = "big" if "_big" in run else "turns"
            s = {x["i"]: x for x in map(json.loads, open(bigset if kind == "big" else turns))}
            rows = [json.loads(l) for l in open(run)]
            lin = lineage(rows)
            for c in sorted({d["c"] for d in rows}):
                ids = [d["i"] for d in sorted(rows, key=lambda d: d["i"]) if d["c"] == c]
                want = (kind, tuple((i, lin[i]) for i in ids))
                if want in done:
                    continue
                done.add(want)
                got, got_len, cut = [], {}, set()
                for i in ids:
                    x = s[i]
                    if len(lin[i]) == 1:
                        cut.add(i)
                        if i != ids[0]:
                            # A long conversation stays parked: a request of it that is given up in its prefill drops it (its marks go with the
                            # other conversation's request below).
                            drop(host, int(port), x)
                        y = next(x for x in fill if x["c"] != c)
                        post(host, int(port), y["path"], dict(y["body"], max_completion_tokens=8), "background")
                        if i != ids[0]:
                            # It may have started from an earlier prompt's end: that request first.
                            for j in [j for j in ids if j < i and got_len.get(j) == lin[i][0]]:
                                post(host, int(port), s[j]["path"], s[j]["body"], s[j]["priority"])
                    got.append(dict(post(host, int(port), x["path"], x["body"], x["priority"]), i=i, c=c))
                    got_len[i] = got[-1].get("prompt")
                g = lineage(got)
                # A start that came out longer than asked took another copy of the conversation (gate2f: parked or on the host), of a past
                # not known here: it and what continues it are no reference.
                lost = False
                for i in ids:
                    lost = (i in cut and i != ids[0] and g[i][-1] != lin[i][0]) or (lost and i not in cut)
                    if lost:
                        g[i] = ("?",) + g[i]
                miss += sum(g[i] != lin[i] for i in ids)
                for d in got:
                    f.write(json.dumps(dict(d, set=kind, lin=g[d["i"]])) + "\n")
                    n += 1
    print("follow: %d requests, %d with another reuse than asked" % (n, miss))


def gaps(turns, host, port, out, *a):
    """On a new server with the sessions off: the requests of the runs (before --) that no solo run (after --) has with the same reuse,
    from the state they started from: an earlier prompt's end of the same conversation, else the prefix pool. One start a conversation;
    another server takes the next."""
    k = a.index("--")
    s = {x["i"]: x for x in map(json.loads, open(turns))}
    have = set()
    for p in a[k + 1:]:
        rows = [json.loads(l) for l in open(p)]
        if "_big" in p or not rows:
            continue
        lin = {} if "lin" in rows[0] else lineage(rows)
        have |= {(d["i"], tuple(d["lin"]) if "lin" in d else lin[d["i"]]) for d in rows if d.get("set", "turns") == "turns"}
    todo, left = {}, 0
    for p in a[:k]:
        rows = [json.loads(l) for l in open(p)]
        lin, size = lineage(rows), {d["i"]: d.get("prompt") for d in rows}
        for d in sorted(rows, key=lambda d: d["i"]):
            i, c = d["i"], d["c"]
            if (i, lin[i]) in have:
                continue
            ids = [e["i"] for e in sorted(rows, key=lambda e: e["i"]) if e["c"] == c]
            at = next(j for j in reversed(ids) if j <= i and len(lin[j]) == 1)
            want = (at, tuple((j, lin[j]) for j in ids if at <= j and lin[j][:1] == lin[at] and len(lin[j]) == j - at + 1))
            if c not in todo:
                todo[c] = (want, [j for j in ids if j < at and size[j] == lin[at][0]][:1])
            elif todo[c][0] != want:
                left += 1
    n = miss = 0
    with open(out, "w") as f:
        for c, ((at, want), pre) in sorted(todo.items()):
            if not pre:
                # The prefix pool takes the leading system turns from another conversation that has the same.
                x = next(x for x in s.values() if x["c"] == c)
                m = [t for t in x["body"]["messages"] if t["role"] in ("system", "developer")] + [{"role": "user", "content": "Say hello."}]
                post(host, int(port), x["path"], dict(x["body"], messages=m, max_completion_tokens=8), x["priority"])
            for j in pre:
                post(host, int(port), s[j]["path"], s[j]["body"], s[j]["priority"])
            got = [dict(post(host, int(port), s[j]["path"], s[j]["body"], s[j]["priority"]), i=j, c=c) for j, _ in want]
            g = lineage(got)
            miss += sum(g[j] != l for j, l in want)
            for d in got:
                f.write(json.dumps(dict(d, set="turns", lin=g[d["i"]])) + "\n")
                n += 1
    print("gaps: %d requests, %d with another reuse than asked, %d left for another server" % (n, miss, left))


def same(run, *solo):
    kind = "big" if "_big" in run else "turns"
    key = lambda d: (d.get("deltas"), d.get("finish"), d.get("prompt"), d.get("out"))
    ref, clash = {}, []
    for p in solo:
        rows = [json.loads(l) for l in open(p)]
        lin = None if rows and "lin" in rows[0] else lineage(rows)
        for d in rows:
            k = (d.get("set") or ("big" if "_big" in p else "turns"), d["i"], tuple(d["lin"]) if lin is None else lin[d["i"]])
            if key(ref.setdefault(k, d)) != key(d):
                clash.append(k)
    rows = [json.loads(l) for l in open(run)]
    lin = lineage(rows)
    at = {d["i"]: ref.get((kind, d["i"], lin[d["i"]])) for d in rows}
    none = [(d["i"], lin[d["i"]]) for d in rows if at[d["i"]] is None]
    diff = [d["i"] for d in rows if at[d["i"]] and key(at[d["i"]]) != key(d)]
    bad = [d["i"] for d in rows if not d.get("finish")]
    ok = bool(rows) and not (diff or none or clash or bad)
    print("%s requests %d, different from alone %s, without a solo run of the same reuse %s, solo runs that disagree %s, not finished %s" % (
        "PASS" if ok else "FAIL", len(rows), diff, none, clash, bad))
    sys.exit(0 if ok else 1)


def moves(*logs):
    """From request logs: what the moves between the turns cost the others' rounds."""
    for p in logs:
        r = [x["data"] for x in map(json.loads, open(p)) if x.get("event") == "request_end" and "moving" in x.get("data", {})]
        a, b, c, d = (sum(x["moving"][k] for x in r) for k in range(4))
        g = sorted(x["between_ms"] for x in r)
        came = [x["park_split_ms"][1] for x in r if x["park"] in ("switched-host", "switched-pool")]
        q = lambda v, f: v[min(len(v) - 1, int(f * len(v)))] if v else 0.0
        print("%s: requests %d, most at once %d; rounds while moving %d at %.3f ms, others %d at %.3f ms, ratio %.4f; longest time between two turns p50 %.1f p90 %.1f max %.1f ms; from the host %d, %.0f ms each; suspended %d; errors %d" % (
            p.split("/")[-1].replace("_requests.jsonl", ""), len(r), max(x["sessions"] for x in r), a, b / max(a, 1), c, d / max(c, 1), (b / max(a, 1)) / max(d / max(c, 1), 1e-9), q(g, 0.5), q(g, 0.9), g[-1] if g else 0.0,
            len(came), sum(came) / max(len(came), 1), sum(x["aside"][0] for x in r), sum(x["finish"] == "error" for x in r)))


def pairs(*a):
    """Rounds of concurrent runs against the same rounds of the same requests alone (same prompt, tokens and drafts): while a state moved, and
    otherwise. pairs <solo requests.jsonl> ... -- <requests.jsonl> ..."""
    k = a.index("--")
    ends = lambda p: [x["data"] for x in map(json.loads, open(p)) if x.get("event") == "request_end" and x.get("data", {}).get("round_log")]
    key = lambda d: (d["prompt_tokens"], d["reused_tokens"], hashlib.sha256(json.dumps(d["tokens"]).encode()).hexdigest())
    solo = {}
    for p in a[:k]:
        for d in ends(p):
            solo.setdefault(key(d), []).append(d["round_log"])
    for p in a[k + 1:]:
        s = [[0, 0.0, 0.0], [0, 0.0, 0.0]]
        n = 0
        for d in ends(p):
            rl = d["round_log"]
            rs = [r for r in solo.get(key(d), []) if [x[:4] for x in r] == [x[:4] for x in rl]]
            n += bool(rs)
            for j, x in enumerate(rl if rs else []):
                v = s[len(x) < 8]
                v[0] += 1
                v[1] += x[4] + x[5]
                v[2] += sorted(r[j][4] + r[j][5] for r in rs)[len(rs) // 2]
        f = lambda v: "%d rounds %.4f (%.0f / %.0f us)" % (v[0], v[1] / max(v[2], 1), v[1] / max(v[0], 1), v[2] / max(v[0], 1))
        print("%s: %d requests paired; while moving %s; otherwise %s" % (p.split("/")[-1].replace("_requests.jsonl", ""), n, f(s[0]), f(s[1])))


def speed(host, port):
    def ask(k, pri, n):
        msgs = [{"role": "user", "content": "Story %d. Write a very long, detailed story about a lighthouse keeper, a storm and a lost ship. Do not stop early." % k}]
        return post(host, int(port), "/v1/chat/completions", {"model": "openclaw/Qwen4-35B-A3B", "messages": msgs, "max_tokens": n, "temperature": 0, "enable_thinking": False, "stream": True,
                    "stream_options": {"include_usage": True}}, pri)
    rate = lambda d: (d["out"] - 1) / (d["last"] - d["first"])
    ref, ok = None, True
    for n in (0, 1, 2, 3):
        res = [None] * n
        th = [threading.Thread(target=lambda j=j: res.__setitem__(j, ask(100 + j, "background", 4000))) for j in range(n)]
        [t.start() for t in th]
        if n:
            time.sleep(1.5)
        m = ask(1, None, 1200)
        [t.join() for t in th]
        ref = ref or m
        r = rate(m) / rate(ref)
        over = all(d["last"] >= m["last"] for d in res)
        ok &= m["deltas"] == ref["deltas"] and (r >= 0.60 or n == 0)
        print("beside %d: main %d tokens, %.1f tok/s, %.3f of alone, first token %.0f ms, same output %s; background %s tok/s, busy to the end %s" % (
            n, m["out"], rate(m), r, 1e3 * (m["first"] - m["t0"]), m["deltas"] == ref["deltas"], ["%.0f" % rate(d) for d in res], over))
    print("PASS" if ok else "FAIL")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    {"build": build, "run": run, "big": big, "cut": lambda *a: run(*a, cut=True), "follow": follow, "gaps": gaps, "moves": moves, "pairs": pairs, "same": same, "speed": speed}[sys.argv[1]](*sys.argv[2:])

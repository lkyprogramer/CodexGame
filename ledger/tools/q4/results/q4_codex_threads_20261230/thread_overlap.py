#!/usr/bin/env python3
"""Do three different Codex threads overlap in time? usage: thread_overlap.py <out dir> <capture dir>
Per turn of m4.py / m4b.py: the main thread and the subagents it started in this turn, told apart by the thread_id each request carries
(client_metadata) and checked against the session files (parent_thread_id). Two spans per request:
  sent    from the arrival of the request to the end of the reply (waiting and prompt reading included)
  output  from the first reasoning, text or tool call to the end of the reply
For both: seconds in which N different threads are inside a span. A thread counts once, however many requests it has open.
Exit 0 if every turn has main + exactly two subagents with a positive three-thread overlap of the sent spans, else 1. Reads only."""
import collections, glob, json, os, sys
sys.dont_write_bytecode = True


def overlap(spans):
    """[(thread, a, b)] -> ({number of different threads: seconds}, longest stretch with 3 or more, its (start, end, threads))"""
    ev = sorted([(b, 0, t) for t, a, b in spans if b > a] + [(a, 1, t) for t, a, b in spans if b > a])
    on, secs, last, start, best = collections.Counter(), collections.Counter(), None, None, (0.0, None)
    for x, up, t in ev:
        n = len(on)
        if last is not None:
            secs[n] += x - last
        on[t] += 1 if up else -1
        if not on[t]:
            del on[t]
        if len(on) >= 3 and start is None:
            start, who = x, sorted(on)
        elif len(on) < 3 and start is not None:
            if x - start > best[0]:
                best = (x - start, (start, x, who))
            start = None
        last = x
    return secs, best


def selftest():
    s, b = overlap([("a", 0, 10), ("a", 1, 9), ("a", 2, 8)])
    assert s[1] == 10 and s[3] == 0 and b[1] is None          # three requests of one thread are one thread
    s, b = overlap([("a", 0, 10), ("b", 2, 8), ("c", 5, 12)])
    assert s[3] == 3 and b == (3, (5, 8, ["a", "b", "c"]))
    s, b = overlap([("a", 0, 5), ("b", 0, 9), ("c", 5, 9)])
    assert s[3] == 0 and b[1] is None                         # touching ends do not overlap


def main(out, cap):
    sys.path.insert(0, os.path.expanduser("~/qwen4-prod/gateway"))
    import capture_gw as cg
    blobs = cg.load_blobs(cap)
    turns = [json.loads(l) for l in open(out + "/turns.jsonl")]
    parent = {}
    for f in glob.glob(out + "/codex_home/sessions/**/rollout-*.jsonl", recursive=True):
        m = json.loads(open(f).readline())["payload"]
        parent[m["id"]] = m.get("parent_thread_id")
    reqs = []
    for r in cg.records(cap):
        if not r["path"].endswith("/responses"):
            continue
        t = next((t for t in turns if t["t0"] <= r["ts"] <= t["t1"]), None)
        if t is None:
            continue
        th = (cg.restore(r, blobs).get("client_metadata") or {}).get("thread_id")
        first = min((r["times"][k] for k in ("first_reasoning", "first_text", "first_tool") if k in r["times"]), default=r["times"]["end"])
        reqs.append((t["s"], t["t"], th, r["ts"], r["ts"] + first, r["ts"] + r["times"]["end"]))
    print("requests %d, without a thread id %d" % (len(reqs), sum(not q[2] for q in reqs)))
    good = 0
    for t in turns:
        w = [q for q in reqs if q[:2] == (t["s"], t["t"])]
        ths = collections.Counter(q[2] for q in w)
        subs = [x for x in ths if x != t["thread"]]
        fam = t["thread"] in ths and len(subs) == 2 and all(parent.get(x) == t["thread"] for x in subs)
        name = {t["thread"]: "main"}
        name.update({x: "sub%d" % (i + 1) for i, x in enumerate(sorted(subs, key=lambda x: min(q[3] for q in w if q[2] == x)))})
        ss, sb = overlap([(q[2], q[3], q[5]) for q in w])
        os_, ob = overlap([(q[2], q[4], q[5]) for q in w])
        ev, n, top = sorted([(q[5], -1) for q in w] + [(q[3], 1) for q in w]), 0, 0
        for _, d in ev:
            n += d; top = max(top, n)
        ok = fam and sb[1] is not None
        good += ok
        where = lambda b: "none" if b[1] is None else "%.2f s at +%.2f..+%.2f (%s)" % (b[0], b[1][0] - t["t0"], b[1][1] - t["t0"], ", ".join("%s ..%s" % (name[x], x[-6:]) for x in b[1][2]))
        print("s%d t%d %s: threads %s; parent of both subagents is the main thread: %s; most requests in flight %d, most threads %d" % (
            t["s"], t["t"], "PASS" if ok else "MISS", ", ".join("%s ..%s %d req" % (name[x], (x or "?")[-6:], c) for x, c in ths.most_common()), fam, top, max(ss, default=0)))
        print("   sent: 2 threads %.1f s, 3 threads %.1f s, longest %s" % (ss[2], ss[3], where(sb)))
        print("   output: 2 threads %.1f s, 3 threads %.1f s, longest %s" % (os_[2], os_[3], where(ob)))
    print("turns with three different threads at once %d of %d" % (good, len(turns)))
    return good != len(turns)


selftest()
sys.exit(main(sys.argv[1], sys.argv[2]))

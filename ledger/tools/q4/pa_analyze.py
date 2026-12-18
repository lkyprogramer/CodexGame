"""pi acceptance analysis (v3.0.453), offline on the lab request log of q4_pa_run.sh (ASTRAL_REQUEST_LOG_ROUNDS=1). Prints aggregates
only (no prompt or output text) and writes requests.csv (numbers per request).
  P0  prompt lookup against the real rounds: at each real anchor, the most recent earlier occurrence of the last n >= G tokens of
      prompt + output so far proposes up to cap 7 tokens (the API session verifies at most 8 rows). Walk simulation per request: a
      proposal costs 50 us + the measured verify time of its width (median of the real rounds with that width in the same context
      bucket) and advances by the tokens the real output agrees with; no proposal uses the real DFlash2 round (its measured
      propose + verify time); a walk that lands inside a real round charges that round's remaining tokens pro rata. The first
      round of each request is always the real one (it carries the draft's catch-up). Under greedy spec the real output is the
      target's choice, so agreement with it is acceptance; the draft's later catch-up after lookup rounds is not charged
      (optimistic for lookup).
  P1  thinking: whether </think> appears, tokens before it, finish = length without it, an empty answer after it.
  P2  reuse class, tokens computed (prompt - reused), prefill and first-token time; of the computed tokens, those an earlier request
      (prompt + output, the last 40 requests) already held are recomputed, the rest are new to the server.
  A task with a non-zero exit (stopped by hand, its timeout, or pi's own error) forms its own group stopped_<task>, outside the totals.
usage: python3 -IB pa_analyze.py <run dir> <tokenizer.json>"""
import collections, csv, json, statistics, sys

O, TOKJ = sys.argv[1], sys.argv[2]
THINK_CLOSE, IM_END = 248069, 248046
CAP, LOOKUP_US, GATES = 7, 50.0, (4, 8, 16)
WS = set(map(chr, (0x120, 0x10A, 0x109)))  # byte-level space, newline, tab

vocab = json.load(open(TOKJ))["model"]["vocab"]
blank = {i for t, i in vocab.items() if t and set(t) <= WS}
blank.add(IM_END)

def kv(f):
    return dict(x.split("=", 1) for x in f if "=" in x)

tasks = []
for l in open(O + "/tasks.txt"):
    f = l.split()
    if f and not l.startswith("check"):
        a = kv(f[1:])
        # a task that did not end by itself (stopped by hand or by its timeout) is its own group, outside the totals
        tasks.append((f[0] if a["rc"] == "0" else "stopped_" + f[0].replace(".", "_"), int(a["requests"]), float(a["wall"]) * 1000))
reqs = []
for l in open(O + "/requests.jsonl"):
    o = json.loads(l)
    if o["event"] == "request_end":
        reqs.append(o["data"])
label = []
for n, k, _ in tasks:
    label += [n] * k
assert len(label) == len(reqs), (len(label), len(reqs))

def bucket(ctx):
    return "<16K" if ctx < 16384 else "16-64K" if ctx < 65536 else "64-128K" if ctx < 131072 else ">=128K"

vt = collections.defaultdict(list)
for d in reqs:
    for c0, dr, acc, kept, pu, vu, *_ in (d.get("round_log") or [])[1:]:
        vt[(bucket(c0), len(dr) + 1)].append(vu)
VT = {k: statistics.median(v) for k, v in vt.items() if len(v) >= 5}

def vcost(ctx, w):
    b = bucket(ctx)
    if (b, w) in VT:
        return VT[(b, w)]
    near = sorted((abs(w2 - w), v) for (b2, w2), v in VT.items() if b2 == b)
    return near[0][1] if near else max(VT.values())

def walk(d, g):
    """(baseline us, simulated us, lookup rounds, tokens from lookup rounds, lookup rounds that accept nothing)"""
    prompt, out, rl = d["prompt"], d["tokens"], d["round_log"]
    seq = prompt + out
    P, n_out = len(prompt), len(out)
    anchors = [r[0] - P for r in rl]
    base = sum(r[4] + r[5] for r in rl)
    idx, built = {}, 0
    t = rl[0][4] + rl[0][5]
    k, ri, used, toks, fail = anchors[0] + rl[0][2] + 1, 0, 0, 0, 0
    while k < n_out:
        while ri + 1 < len(anchors) and anchors[ri + 1] <= k:
            ri += 1
        end = P + k + 1
        while built + g <= end - 1:  # occurrences that end before the last token
            idx[tuple(seq[built:built + g])] = built
            built += 1
        pos = idx.get(tuple(seq[end - g:end])) if end >= g else None
        prop = seq[pos + g:min(pos + g + CAP, end)] if pos is not None else None
        if prop:
            a = 0
            while a < len(prop) and k + 1 + a < n_out and out[k + 1 + a] == prop[a]:
                a += 1
            t += LOOKUP_US + vcost(P + k, len(prop) + 1)
            used += 1; toks += a + 1; fail += a == 0
            k += a + 1
            continue
        r = rl[ri]
        span = r[2] + 1
        if anchors[ri] == k:
            t += r[4] + r[5]
            k += span
        else:
            stop = anchors[ri] + span
            t += max(0, stop - k) / span * (r[4] + r[5])
            k = max(stop, k + 1)
    return base, t, used, toks, fail

def lcp(a, b):
    n, i, B = min(len(a), len(b)), 0, 1024
    while i + B <= n and a[i:i + B] == b[i:i + B]:
        i += B
    while i < n and a[i] == b[i]:
        i += 1
    return i

def reusable(i):
    """(longest common prefix of request i's prompt with an earlier request's prompt + output, that request's prompt length)"""
    p = reqs[i].get("prompt") or []
    best = (0, 0)
    for j in range(max(0, i - 40), i):
        q = reqs[j]
        s = (q.get("prompt") or []) + (q["tokens"] or [])
        best = max(best, (lcp(p, s), len(q.get("prompt") or [])))
    return best

rows = []
P0 = collections.defaultdict(lambda: [0.0, 0.0, 0, 0, 0])
real = collections.defaultdict(lambda: [0, 0, 0.0, 0])
mism = 0
for i, d in enumerate(reqs):
    out, prompt, rl = d["tokens"] or [], d.get("prompt") or [], d.get("round_log") or []
    tier = label[i].split(".")[0]
    P = len(prompt)
    for c0, dr, acc, kept, pu, vu, *_ in rl:
        k = c0 - P
        if k + 1 + acc <= len(out) and out[k + 1:k + 1 + acc] != dr[:acc]:
            mism += 1
        rr = real[(tier + ("" if d["mode"] == "spec" else "/" + d["mode"]), bucket(P))]
        rr[0] += 1; rr[1] += acc + 1; rr[2] += pu + vu; rr[3] += len(dr)
    if THINK_CLOSE in out:
        j = out.index(THINK_CLOSE)
        think, closed, ans = j, 1, sum(1 for x in out[j + 1:] if x not in blank)
    else:
        think, closed, ans = len(out), 0, 0
    can, prevp = reusable(i)
    rows.append(dict(i=i, task=label[i], prompt=d["prompt_tokens"], reuse=d["reuse"], reused=d["reused_tokens"], computed=d["prompt_tokens"] - d["reused_tokens"],
                     reusable=can, recomputed=max(0, can - d["reused_tokens"]), in_prev_output=max(0, can - max(prevp, d["reused_tokens"])),
                     prefill_ms=round(d["prefill_ms"] or 0, 1), first_ms=round(d["first_ms"] or 0, 1), decode_ms=round(d["decode_ms"] or 0, 1),
                     out=len(out), finish=d["finish"], mode=d["mode"], think=think, think_closed=closed, answer=ans, rounds=d["rounds"], accepted=d["accepted"],
                     park=d["park"], park_ms=round(d["park_ms"] or 0, 1)))
    if rl and d["mode"] in ("spec", "spec-sampled") and prompt and out:
        sm = "" if d["mode"] == "spec" else "/sampled"
        for g in GATES:
            b, t, u, tk, f = walk(d, g)
            for key in ((tier + sm, g),) + ((("all" + sm, g), (bucket(P) + sm, g)) if not tier.startswith("stopped") else ()):
                a = P0[key]
                a[0] += b; a[1] += t; a[2] += u; a[3] += tk; a[4] += f

with open(O + "/requests.csv", "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0]))
    w.writeheader(); w.writerows(rows)

def pct(a, b):
    return 100.0 * a / b if b else 0.0

print("requests %d (round records checked against the output: %d mismatches)" % (len(reqs), mism))
print("\n== engine time by task group ==")
grp = collections.defaultdict(lambda: [0, 0.0, 0.0, 0, 0])
for r in rows:
    g = grp[r["task"].split(".")[0]]
    g[0] += 1; g[1] += r["prefill_ms"]; g[2] += r["decode_ms"]; g[3] += r["out"]; g[4] = max(g[4], r["prompt"])
for k, (n, pf, dc, o, mx) in sorted(grp.items()):
    print("%-8s requests %3d  max prompt %6d  prefill %7.0f ms  decode %7.0f ms (%.1f%% of engine time)  output %6d tokens, %.2f ms/token" % (k, n, mx, pf, dc, pct(dc, pf + dc), o, dc / o if o else 0))
print("wall vs engine per group (the rest is pi, tools, HTTP and queueing):")
for k in sorted(grp):
    wl = sum(v for n, _, v in tasks if n.split(".")[0] == k)
    print("  %-8s wall %8.0f ms, engine %8.0f ms (%.1f%%)" % (k, wl, grp[k][1] + grp[k][2], pct(grp[k][1] + grp[k][2], wl)))

main = [r for r in rows if not r["task"].startswith("stopped_")]
print("\n== P2: reuse (groups other than stopped) ==")
cls = collections.defaultdict(lambda: [0, 0, 0.0, []])
for r in main:
    c = r["reuse"] if r["reuse"] != "continue" else ("continue, computed >= 4096" if r["computed"] >= 4096 else "continue, computed < 4096")
    a = cls[c]; a[0] += 1; a[1] += r["computed"]; a[2] += r["prefill_ms"]; a[3].append(r["first_ms"])
tot_pf = sum(r["prefill_ms"] for r in main)
tot_p = sum(r["prompt"] for r in main)
tot_r = sum(r["reused"] for r in main)
print("prompt tokens %d, reused %d (%.1f%%); prefill %.0f ms" % (tot_p, tot_r, pct(tot_r, tot_p), tot_pf))
tot_c = sum(r["computed"] for r in main)
rec = sum(r["recomputed"] for r in main)
print("computed %d tokens: new to the server %d (%.1f%%), recomputed although an earlier request held them %d (%.1f%%; of these %d were the earlier request's output)" % (
    tot_c, tot_c - rec, pct(tot_c - rec, tot_c), rec, pct(rec, tot_c), sum(r["in_prev_output"] for r in main)))
big = sorted(main, key=lambda r: -r["recomputed"])[:5]
print("largest recomputes (tokens, prompt, reuse class, first token ms): " + "; ".join("%d of %d %s %.0f" % (r["recomputed"], r["prompt"], r["reuse"], r["first_ms"]) for r in big))
for c, (n, comp, pf, fm) in sorted(cls.items()):
    print("  %-28s %3d requests, computed %7d tokens, prefill %7.0f ms (%.1f%% of prefill), first token median %.0f ms, max %.0f ms" % (c, n, comp, pf, pct(pf, tot_pf), statistics.median(fm), max(fm)))

print("\n== P1: thinking ==")
for k in sorted(grp):
    rs = [r for r in rows if r["task"].split(".")[0] == k]
    th = sum(r["think"] for r in rs); o = sum(r["out"] for r in rs)
    unclosed = [r for r in rs if not r["think_closed"]]
    lengthed = [r for r in unclosed if r["finish"] == "length"]
    empty = [r for r in rs if r["think_closed"] and r["answer"] == 0]
    dec = sum(r["decode_ms"] for r in rs)
    print("  %-8s thinking %d of %d output tokens (%.1f%%); not closed %d (finish length %d, %.1f%% of decode); closed with empty answer %d; longest thinking %d" % (
        k, th, o, pct(th, o), len(unclosed), len(lengthed), pct(sum(r["decode_ms"] for r in lengthed), dec), len(empty), max(r["think"] for r in rs)))

print("\n== DFlash2 rounds as served (greedy spec; /spec-sampled marks sampled requests) ==")
for (tier, b), (n, tk, us, dl) in sorted(real.items()):
    print("  %-8s %-8s rounds %5d  tokens/round %.2f  drafts/round %.2f  %.3f ms/token" % (tier, b, n, tk / n, dl / n, us / tk / 1000))
print("measured verify ms by context bucket and width (median, rounds after the first):")
for b in ("<16K", "16-64K", "64-128K", ">=128K"):
    ws = [(w, VT[(b, w)]) for w in range(1, 9) if (b, w) in VT]
    if ws:
        print("  %-8s %s" % (b, "  ".join("w%d %.2f" % (w, v / 1000) for w, v in ws)))

print("\n== P0: prompt lookup at cap 7 replacing DFlash2 when the last n >= G tokens recur (walk simulation; /sampled: agreement with the sampled output stands in for acceptance) ==")
for key in sorted(P0, key=str):
    b, t, u, tk, f = P0[key]
    print("  %-10s G %2d: real %8.0f ms -> %8.0f ms, %+.1f%% tokens/s; lookup rounds %d (%.2f tokens/round, %.0f%% accept nothing)" % (
        key[0], key[1], b / 1000, t / 1000, pct(b, t) - 100 if t else 0, u, tk / u if u else 0, pct(f, u)))

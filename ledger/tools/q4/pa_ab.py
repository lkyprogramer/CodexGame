"""v3.0.455 P0 A/B: two pi acceptance runs of q4_pa_run_v4.sh (the same tasks, ASTRAL_Q4_LOOKUP off and on) side by side, from
their tasks.txt and lab request logs (aggregates only: no prompt or output text).
  per task group: tasks, failures (rc != 0, outside the sums), checks passed, wall, engine prefill and decode, output tokens,
    decode ms/token, rounds and tokens/round; decode ms/token by context bucket;
  the lookup arm's rounds: share from the lookup, tokens/round and host propose / verify time of lookup and DFlash2 rounds;
  paired: tasks present in both with rc 0, wall ratio per group; under greedy decoding, requests whose output tokens are equal.
usage: python3 -IB pa_ab.py <off run dir> <on run dir>"""
import collections, json, statistics, sys

def bucket(ctx):
    return "<16K" if ctx < 16384 else "16-64K" if ctx < 65536 else "64-128K" if ctx < 131072 else ">=128K"

def load(o):
    tasks, checks, reqs = [], [], []
    for l in open(o + "/tasks.txt"):
        f = l.split()
        if not f:
            continue
        a = dict(x.split("=", 1) for x in f[1:] if "=" in x)
        if f[0] == "check":
            checks.append((f[1], a.get("rc")))
        else:
            tasks.append((f[0], int(a["rc"]), float(a["wall"]), int(a["requests"])))
    for l in open(o + "/requests.jsonl"):
        x = json.loads(l)
        if x["event"] == "request_end":
            reqs.append(x["data"])
    assert sum(t[3] for t in tasks) == len(reqs), (o, sum(t[3] for t in tasks), len(reqs))
    by, i = {}, 0
    for n, rc, w, k in tasks:
        by[n] = (rc, w, reqs[i:i + k])
        i += k
    return by, checks

def grp(n):
    return n.split(".")[0]

def summary(name, by, checks):
    g = collections.defaultdict(lambda: collections.Counter())
    bk = collections.defaultdict(lambda: [0.0, 0])
    for n, (rc, w, rs) in by.items():
        c = g[grp(n)]
        c["tasks"] += 1
        if rc != 0:
            c["failed"] += 1
            continue
        c["wall_ms"] += w * 1000
        for d in rs:
            out = len(d.get("tokens") or [])
            c["requests"] += 1; c["prefill_ms"] += d["prefill_ms"] or 0; c["decode_ms"] += d["decode_ms"] or 0; c["out"] += out
            c["rounds"] += d["rounds"] or 0; c["accepted"] += d["accepted"] or 0
            c["lookups"] += d.get("lookup_rounds") or 0; c["lookup_acc"] += d.get("lookup_accepted") or 0
            if out > 1 and d["decode_ms"]:
                b = bk[(grp(n), bucket(d["prompt_tokens"]))]
                b[0] += d["decode_ms"]; b[1] += out - 1
    ck = collections.defaultdict(lambda: [0, 0])
    for n, rc in checks:
        ck[grp(n)][0] += rc == "0"; ck[grp(n)][1] += 1
    print("== %s" % name)
    for k in sorted(g):
        c = g[k]
        print("  %-8s tasks %2d failed %d checks %d/%d  wall %8.0f ms  prefill %7.0f ms  decode %8.0f ms  out %6d  %.3f ms/token  rounds %5d  %.2f tokens/round  lookup rounds %5d (%.2f accepted/round)" % (
            k, c["tasks"], c["failed"], ck[k][0], ck[k][1], c["wall_ms"], c["prefill_ms"], c["decode_ms"], c["out"], c["decode_ms"] / max(1, c["out"]),
            c["rounds"], (c["accepted"] + c["rounds"]) / max(1, c["rounds"]), c["lookups"], c["lookup_acc"] / max(1, c["lookups"])))
    for (k, b), (ms, n) in sorted(bk.items()):
        print("    %-8s %-8s decode %.3f ms/token over %d tokens" % (k, b, ms / n, n))
    return g, bk

def rounds(name, by):
    rr = collections.defaultdict(lambda: [0, 0, [], []])
    for n, (rc, w, rs) in by.items():
        if rc != 0:
            continue
        for d in rs:
            for r in d.get("round_log") or []:
                lk = len(r) > 6 and r[6] == 1
                a = rr[(grp(n), bucket(r[0]), "lookup" if lk else "dflash2")]
                a[0] += 1; a[1] += r[2] + 1; a[2].append(r[4]); a[3].append(r[5])
    print("  rounds of %s by source (tokens/round, median host propose / verify+commit us):" % name)
    for k, (n, tk, pu, vu) in sorted(rr.items()):
        print("    %-8s %-8s %-8s rounds %5d  %.2f tokens/round  propose %5.0f us  verify %6.0f us" % (k[0], k[1], k[2], n, tk / n, statistics.median(pu), statistics.median(vu)))

(xa, xc), (ya, yc) = load(sys.argv[1]), load(sys.argv[2])
gx, bx = summary("off " + sys.argv[1].rstrip("/").split("/")[-1], xa, xc)
rounds("off", xa)
gy, by_ = summary("on  " + sys.argv[2].rstrip("/").split("/")[-1], ya, yc)
rounds("on", ya)
print("== on vs off")
for k in sorted(set(gx) | set(gy)):
    a, b = gx[k], gy[k]
    if a["out"] and b["out"]:
        print("  %-8s decode ms/token %.3f -> %.3f (%+.1f%% tokens/s); wall (each arm's tasks with rc 0) %.0f -> %.0f ms" % (
            k, a["decode_ms"] / a["out"], b["decode_ms"] / b["out"], 100.0 * (a["decode_ms"] / a["out"]) / (b["decode_ms"] / b["out"]) - 100, a["wall_ms"], b["wall_ms"]))
for key in sorted(set(bx) & set(by_)):
    (ma, na), (mb, nb) = bx[key], by_[key]
    print("    %-8s %-8s %.3f -> %.3f ms/token (%+.1f%% tokens/s)" % (key[0], key[1], ma / na, mb / nb, 100.0 * (ma / na) / (mb / nb) - 100))
pw = collections.defaultdict(lambda: [0.0, 0.0, 0, 0, 0, 0])
for n in sorted(set(xa) & set(ya)):
    (rx, wx, sx), (ry, wy, sy) = xa[n], ya[n]
    if rx or ry:
        continue
    p = pw[grp(n)]
    p[0] += wx; p[1] += wy; p[2] += 1
    for d1, d2 in zip(sx, sy):
        p[3] += 1
        p[4] += (d1.get("tokens") or []) == (d2.get("tokens") or [])
    p[5] += len(sx) == len(sy)
print("  paired tasks (rc 0 in both): wall off -> on; requests compared, with equal output tokens; tasks with equal request counts")
for k, (wx, wy, nt, nr, eq, same) in sorted(pw.items()):
    print("    %-8s %2d tasks  %.1f -> %.1f s (%+.1f%%)  requests %d, equal outputs %d  equal counts %d/%d" % (k, nt, wx, wy, 100.0 * wx / wy - 100 if wy else 0, nr, eq, same, nt))

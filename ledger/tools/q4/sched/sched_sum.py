"""Q4-25 (v3.0.462): summary of a q4_sched_gate.sh run fetched to <dir> (phase dirs with requests.jsonl and the driver's .json).
Prints G1 (hp test against ref; each overlap phase's answers against solo), the interactive request's TTFT in each phase and
its excess over solo (bound: one launch and one switch, 0.5 s), B's wall time, and the request log's yields (request_yield:
tokens held; B's request_end: yields, park, reuse). usage: python3 -IB sched_sum.py <dir>"""
import hashlib, json, os, sys
b = sys.argv[1]
BOUND = 0.5
def path(ph, f):
    return os.path.join(b, ph, f)
def drv(ph):
    for f in sorted(os.listdir(os.path.join(b, ph))):
        if f.endswith(".json"):
            return json.load(open(path(ph, f)))
def recs(ph):
    return [json.loads(l) for l in open(path(ph, "requests.jsonl"))]
def has(ph):
    return os.path.exists(path(ph, "requests.jsonl"))
def sha(s):
    return hashlib.sha256(s.encode()).hexdigest()[:12]
ok = True
if has("ref") and has("test"):
    ref = {r["name"]: r["content"] for r in drv("ref")}
    t = drv("test")
    same = sum(1 for r in t if ref.get(r["name"]) == r["content"])
    yl = sum(1 for r in recs("test") if r["event"] == "request_yield")
    print("G1 test (SCHED=1, sequential): %d/%d answers equal to ref; yields %d" % (same, len(t), yl))
    ok &= same == len(t) == len(ref)
if not has("solo"):
    sys.exit(0)
solo = {r["name"]: r for r in drv("solo")}
print("solo: " + "  ".join("%s ttft=%.3f wall=%.2f" % (n, r["first_s"], r["wall_s"]) for n, r in sorted(solo.items())))
for ph in ("fifo", "bg", "cost"):
    if not has(ph):
        continue
    rows = {r["name"]: r for r in drv(ph)}
    rl = recs(ph)
    ends = {r["request_id"]: r["data"] for r in rl if r["event"] == "request_end"}
    ylds = [r for r in rl if r["event"] == "request_yield"]
    same = sum(1 for n, r in rows.items() if solo.get(n, {}).get("content") == r["content"])
    print("%s: %d/%d answers equal to solo; %d yields (held %s)" % (ph, same, len(rows), len(ylds), [y["data"]["held"] for y in ylds]))
    ok &= same == len(rows) == len(solo)
    for k in range(3):
        bn, i_n = "B%d" % k, "I%d" % k
        if bn not in rows or i_n not in rows:
            continue
        B, I = rows[bn], rows[i_n]
        e = ends.get(B["id"], {})
        ei = ends.get(I["id"], {})
        ex = I["first_s"] - solo[i_n]["first_s"]
        print("  k=%d I ttft=%.3f (solo %.3f, +%.3f) class=%s | B ttft=%.3f wall=%.2f (solo %.2f) class=%s yields=%s park=%s reuse=%s reused=%s park_ms=%s sha_B=%s sha_I=%s"
              % (k, I["first_s"], solo[i_n]["first_s"], ex, ei.get("class"), B["first_s"], B["wall_s"], solo[bn]["wall_s"], e.get("class"), e.get("yields"), e.get("park"), e.get("reuse"),
                 e.get("reused_tokens"), e.get("park_ms"), sha(B["content"]), sha(I["content"])))
        if ph != "fifo":
            ok &= ex <= BOUND and (e.get("yields") or 0) >= 1
print("RESULT", "PASS" if ok else "FAIL")

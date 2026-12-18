"""v3.0.465 gate summary: compares the phases of q4_tb_gate.sh (answers.json of each) and prints one line per check, then PASS or
FAIL. Token ids are compared, not printed (think close id 248069).
usage: python3 -IB tb_sum.py <gate out dir>
       python3 -IB tb_sum.py http <HTTP gate out dir>: the thinking budget of the requests in its request log (counts only)"""
import json, sys

if sys.argv[1] == "http":
    ends = [json.loads(l)["data"] for l in open(sys.argv[2] + "/requests.jsonl") if '"request_end"' in l]
    ends = [d for d in ends if "mode" in d]
    bud = [d for d in ends if d.get("think_budget") is not None]
    forced = [d for d in bud if d.get("think_forced")]
    tt = sorted(d["think_tokens"] for d in bud)
    print("requests %d, with a thinking budget %d (budgets %s), forced closes %d" % (len(ends), len(bud), sorted({d["think_budget"] for d in bud}), len(forced)))
    if tt:
        print("think_tokens: median %d, max %d, at the budget %d" % (tt[len(tt) // 2], tt[-1], sum(1 for d in bud if d["think_tokens"] >= d["think_budget"])))
    print("finish of the forced: %s" % {f: sum(1 for d in forced if d.get("finish") == f) for f in sorted({d.get("finish") for d in forced}, key=str)})
    print("finish of all: %s" % {f: sum(1 for d in ends if d.get("finish") == f) for f in sorted({d.get("finish") for d in ends}, key=str)})
    sys.exit(0)

O, CLOSE, B = sys.argv[1], 248069, 64
A = {}
for ph in ("off", "old", "bud", "env"):
    try:
        A[ph] = {a["name"]: a for a in json.load(open("%s/%s/answers.json" % (O, ph)))}
    except FileNotFoundError:
        print("missing phase", ph)
ok = True

def check(what, cond):
    global ok
    ok = ok and bool(cond)
    print("%-4s %s" % ("ok" if cond else "FAIL", what))

def think_len(t):
    return t.index(CLOSE) if CLOSE in t else len(t)

for ph, v in A.items():
    print("%-4s %s" % (ph, "  ".join("%s:%s/%s/think %s/%s/forced %s/n %d" % (n, a["mode"], a["finish"], think_len(a["tokens"]), a["think_tokens"], a["think_forced"], len(a["tokens"])) for n, a in v.items())))
if {"off", "old"} <= set(A):
    check("no budget: the new binary equals the deployed one (G, S, GP, SP)", all(A["off"][n]["tokens"] == A["old"][n]["tokens"] for n in ("G", "S", "GP", "SP")))
    check("no budget: nothing logged as budgeted", all(A["off"][n]["think_budget"] is None for n in ("G", "S", "GP", "SP")))
if {"off", "bud"} <= set(A):
    off, bud = A["off"], A["bud"]
    end = None
    for x in ("G", "S", "GP", "SP"):
        b, u = bud[x + "64"]["tokens"], off[x]["tokens"]
        check("%s: the unbudgeted reasoning is longer than %d (%d)" % (x, B, think_len(u)), think_len(u) > B)
        check("%s64: its first %d tokens equal %s's" % (x, B, x), b[:B] == u[:B])
        tail = b[B:B + b[B:].index(CLOSE) + 1] if CLOSE in b[B:] else None
        end = end or tail
        check("%s64: then the closing text (the same in all, ending with </think>), </think> once, the closing sentence in the reasoning" % x,
              tail is not None and tail == end and b.count(CLOSE) == 1 and bud[x + "64"]["ends_with_close_sentence"])
        check("%s64: think_budget %d, think_tokens %d, forced, an answer after it (finish %s)" % (x, B, B, bud[x + "64"]["finish"]),
              bud[x + "64"]["think_budget"] == B and bud[x + "64"]["think_tokens"] == B and bud[x + "64"]["think_forced"] is True and len(b) > B + len(end or []) and bud[x + "64"]["finish"] in ("stop", "length"))
    check("GBIG (budget 100000) equals G and is not forced", bud["GBIG"]["tokens"] == off["G"]["tokens"] and bud["GBIG"]["think_forced"] is False)
    check("GOFF (effort off): no budget applied", bud["GOFF"]["think_budget"] is None and bud["GOFF"]["think_forced"] is None)
    g1 = bud["G1"]["tokens"]
    check("G1 (budget 1): G's first token, then the closing text", g1[:1] == off["G"]["tokens"][:1] and end is not None and g1[1:1 + len(end)] == end and bud["G1"]["think_tokens"] == 1)
    print("info GP64 equals G64 (plain vs speculative after the close): %s" % (bud["GP64"]["tokens"] == bud["G64"]["tokens"]))
if {"env", "bud", "off"} <= set(A):
    env = A["env"]
    check("env default 64: G equals G64", env["G"]["tokens"] == A["bud"]["G64"]["tokens"] and env["G"]["think_budget"] == B)
    check("env default 64: a request's own budget wins (GBIG equals G)", env["GBIG"]["tokens"] == A["off"]["G"]["tokens"] and env["GBIG"]["think_budget"] == 100000)
    r = env["RESP"]
    check("env default 64: the Responses request gets it (forced %s, think_tokens %s, finish %s)" % (r["think_forced"], r["think_tokens"], r["finish"]),
          r["think_budget"] == B and (r["think_forced"] is True or think_len(r["tokens"]) < B) and r["ends_with_close_sentence"] == bool(r["think_forced"]))
print("PASS" if ok and len(A) == 4 else "FAIL")

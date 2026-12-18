#!/usr/bin/env python3
"""v3.0.478 V1 server gate verdict (rules declared in q4_v1_478_gate.sh before the run). Usage: python3 -IB q4_v1_478_gate_verdict.py <run dir>
Arms P (production binary cc8ebbd, production environment) and N (fork 9f075d4, same environment + ASTRAL_Q4_Q6MMA_PIPE=1).
Reads only counts and timings from the request logs and the evalset grades; token lists are compared, never printed."""
import json, math, os, random, statistics, sys
q = sys.argv[1]

def lines(p):
    try: return [json.loads(l) for l in open(p) if l.strip()]
    except (OSError, ValueError): return []

D = {a: lines(os.path.join(q, "dec_%s.jsonl" % a)) for a in "PN"}
def fine(x): return x["status"] == 200 and x.get("finish") in ("stop", "length") and not x.get("error")
hs2 = all(len(v) == 24 and sum(fine(x) for x in v) == 24 for v in D.values())
print("HS2", "PASS" if hs2 else "FAIL", {a: (len(v), sum(fine(x) for x in v)) for a, v in D.items()})
cold = {}
for n in (32768, 204800):
    row = []
    for a in "PN":
        xs = [x for x in D[a] if x["tokens_target"] == n and x["ok"] and x.get("first_valid_ms") is not None and x.get("usage")]
        dms = sum(x["total_ms"] - x["first_valid_ms"] for x in xs); dtk = sum(x["usage"]["completion_tokens"] - 1 for x in xs)
        f0 = statistics.median([x["first_valid_ms"] for x in xs if x["q"] == 0] or [float("nan")])
        f1 = statistics.median([x["first_valid_ms"] for x in xs if x["q"] > 0] or [float("nan")])
        cold[(n, a)] = f0
        row.append("%s %.3f ms/token (%d answers, %d tokens), first valid %.0f (cold) / follow-up %.0f ms" % (a, dms / dtk if dtk else 0, len(xs), dtk, f0, f1))
    print("DEC %d:" % n, " | ".join(row))

def ends(p): return [x["data"] for x in lines(p) if x.get("event") == "request_end"]
RP, RN = ends(os.path.join(q, "reqlog_P.jsonl")), ends(os.path.join(q, "reqlog_N.jsonl"))
paired = len(RP) == len(RN) == 549 and all(a.get("prompt_tokens") == b.get("prompt_tokens") for a, b in zip(RP, RN))
print("PAIRED", paired, len(RP), len(RN))
cls = ["dec32K"] * 12 + ["dec200K"] * 12 + ["greedy"] * 420 + ["think"] * 105
pairs = list(zip(RP, RN, cls)) if paired else []
# C0: the change keeps the bits, so every greedy request's output tokens must be identical; think (sampled) reported
same = {c: (sum(a.get("tokens") == b.get("tokens") for a, b, k in pairs if k == c), sum(1 for *_, k in pairs if k == c)) for c in ("dec32K", "dec200K", "greedy", "think")}
c0 = paired and all(same[c][0] == same[c][1] for c in ("dec32K", "dec200K", "greedy"))
print("C0", "PASS" if c0 else "FAIL", "identical output tokens per class (identical, paired):", same)
# G1: decode ms per speculative round, N/P, all paired requests with rounds in both arms; 95% paired bootstrap (4,000, seed 478)
def sel(ps): return [(a, b) for a, b, _ in ps if a.get("rounds") and b.get("rounds") and a.get("mode", "").startswith("spec") and b.get("mode", "").startswith("spec")]
def ratios(s):
    tp = sum(len(a["tokens"]) for a, _ in s); tn = sum(len(b["tokens"]) for _, b in s)
    rp = sum(a["rounds"] for a, _ in s); rn = sum(b["rounds"] for _, b in s)
    mp = sum(a["decode_ms"] for a, _ in s); mn = sum(b["decode_ms"] for _, b in s)
    return dict(n=len(s), mspr_P=mp / rp, mspr_N=mn / rn, mspr=(mn / rn) / (mp / rp), tpr=(tn / rn) / (tp / rp), mspt=(mn / tn) / (mp / tp), rounds_P=rp, rounds_N=rn)
random.seed(478)
def ci(s, k):
    bs = sorted(ratios([random.choice(s) for _ in s])[k] for _ in range(4000))
    return bs[100], bs[3899]
allp = sel(pairs)
G = ratios(allp) if allp else None
lo, hi = ci(allp, "mspr") if allp else (None, None)
g1 = paired and G is not None and G["mspr"] <= 0.985 and hi < 1.0
print("G1", "PASS" if g1 else "FAIL", "ms/round N/P %.4f [%.4f, %.4f] (limit 0.985, upper < 1); P %.3f N %.3f ms/round over %d requests, %d / %d rounds; tokens/round N/P %.4f, ms/token N/P %.4f"
      % (G["mspr"], lo, hi, G["mspr_P"], G["mspr_N"], G["n"], G["rounds_P"], G["rounds_N"], G["tpr"], G["mspt"]) if G else "no pairs")
for c in ("dec32K", "dec200K", "greedy", "think"):
    s = sel([p for p in pairs if p[2] == c])
    if s:
        r = ratios(s); l, h = ci(s, "mspr")
        print("CLASS %s: %d requests, ms/round P %.3f N %.3f, N/P %.4f [%.4f, %.4f]; tokens/round N/P %.4f; ms/token N/P %.4f" % (c, r["n"], r["mspr_P"], r["mspr_N"], r["mspr"], l, h, r["tpr"], r["mspt"]))
# G2: prefill not slower: the cold first request at 32K and 200K (first valid token) and the evalset prefill time, N/P
pre = [(a, b) for a, b, k in pairs if k in ("greedy", "think") and a.get("reused_tokens") == b.get("reused_tokens")]
pp, pn = sum(a.get("prefill_ms") or 0 for a, _ in pre), sum(b.get("prefill_ms") or 0 for _, b in pre)
c32, c200 = cold[(32768, "N")] / cold[(32768, "P")], cold[(204800, "N")] / cold[(204800, "P")]
g2 = paired and c32 <= 1.03 and c200 <= 1.03 and pn / pp <= 1.02
print("G2", "PASS" if g2 else "FAIL", "cold first valid N/P 32K %.4f 200K %.4f (limit 1.03); evalset prefill %d requests P %.0f N %.0f ms, N/P %.4f (limit 1.02)" % (c32, c200, len(pre), pp, pn, pn / pp if pp else 0))
EQ = {(a, md): {x["id"]: x for x in lines(os.path.join(q, "eq_%s_%s.jsonl" % (md, a)))} for a in "PN" for md in ("greedy", "think")}
gp, gn = EQ[("P", "greedy")], EQ[("N", "greedy")]
ids = sorted(set(gp) & set(gn))
pa = sum(gp[i]["grade"] == "pass" for i in ids); pn_ = sum(gn[i]["grade"] == "pass" for i in ids)
b = sum(gp[i]["grade"] == "pass" and gn[i]["grade"] != "pass" for i in ids); c = sum(gn[i]["grade"] == "pass" and gp[i]["grade"] != "pass" for i in ids)
eq1 = len(ids) == 420 and b - c <= 1.64 * math.sqrt(b + c) and pn_ >= pa - 8
print("EQ1", "PASS" if eq1 else "FAIL", "greedy %d items: pass P %d N %d; b %d c %d; identical answers %d" % (len(ids), pa, pn_, b, c, sum(gp[i]["content_sha"] == gn[i]["content_sha"] for i in ids)))
tp_, tn_ = EQ[("P", "think")], EQ[("N", "think")]
tids = sorted(set(tp_) & set(tn_))
qp = sum(tp_[i]["grade"] == "pass" for i in tids); qn = sum(tn_[i]["grade"] == "pass" for i in tids)
eq2 = len(tids) == 105 and qn >= qp - 3
print("EQ2", "PASS" if eq2 else "FAIL", "think %d items: pass P %d N %d; identical answers %d" % (len(tids), qp, qn, sum(tp_[i]["content_sha"] == tn_[i]["content_sha"] for i in tids)))
ok = hs2 and paired and c0 and g1 and g2 and eq1 and eq2
print("V1", "GO" if ok else "NO_GO")
json.dump({"paired": paired, "identical": same, "g1": G, "g1_ci": [lo, hi], "cold": {"%d_%s" % k: v for k, v in cold.items()}, "prefill_ms": [pp, pn],
           "eq1": {"pass_P": pa, "pass_N": pn_, "b": b, "c": c}, "eq2": {"pass_P": qp, "pass_N": qn}, "verdict": "GO" if ok else "NO_GO"},
          open(os.path.join(q, "gate_summary.json"), "w"), indent=1)

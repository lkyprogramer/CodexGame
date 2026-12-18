#!/usr/bin/env python3
"""v3.0.476 A0 verdict (rules in q4_a0_476.sh, declared before the run). Usage: python3 -IB q4_a0_476_verdict.py <run dir>
Reads only counts and timings from the request logs and the evalset grades; prints no prompt, answer or token id."""
import json, math, os, statistics, sys
q = sys.argv[1]

def lines(p):
    try: return [json.loads(l) for l in open(p) if l.strip()]
    except (OSError, ValueError): return []

D = {a: lines(os.path.join(q, "dec_%s.jsonl" % a)) for a in "PH"}
def fine(x): return x["status"] == 200 and x.get("finish") in ("stop", "length") and not x.get("error")
ok2 = all(len(v) == 24 and sum(fine(x) for x in v) == 24 for v in D.values())
print("HS2", "PASS" if ok2 else "FAIL", {a: (len(v), sum(fine(x) for x in v)) for a, v in D.items()})
for n in (32768, 204800):
    row = []
    for a in "PH":
        xs = [x for x in D[a] if x["tokens_target"] == n and x["ok"] and x.get("first_valid_ms") is not None and x.get("usage")]
        dms = sum(x["total_ms"] - x["first_valid_ms"] for x in xs); dtk = sum(x["usage"]["completion_tokens"] - 1 for x in xs)
        f0 = statistics.median([x["first_valid_ms"] for x in xs if x["q"] == 0] or [float("nan")])
        f1 = statistics.median([x["first_valid_ms"] for x in xs if x["q"] > 0] or [float("nan")])
        row.append("%s %.3f ms/token (%d answers, %d tokens), first valid %.0f / follow-up %.0f ms" % (a, dms / dtk if dtk else 0, len(xs), dtk, f0, f1))
    print("DEC %d:" % n, " | ".join(row))

def ends(p): return [x["data"] for x in lines(p) if x.get("event") == "request_end"]
RP, RH = ends(os.path.join(q, "reqlog_P.jsonl")), ends(os.path.join(q, "reqlog_H.jsonl"))
paired = len(RP) == len(RH) == 549 and all(a.get("prompt_tokens") == b.get("prompt_tokens") for a, b in zip(RP, RH))
print("PAIRED", paired, len(RP), len(RH))
cls = ["dec32K"] * 12 + ["dec200K"] * 12 + ["greedy"] * 420 + ["think"] * 105
def stats(pairs):
    sp = [(a, b) for a, b in pairs if a.get("mode") == "spec" and b.get("mode") == "spec" and a.get("rounds") and b.get("rounds")]
    same = [(a, b) for a, b in sp if a.get("tokens") == b.get("tokens")]
    r = {}
    for k, s in (("all", sp), ("same", same)):
        tp = sum(len(a["tokens"]) for a, _ in s); th = sum(len(b["tokens"]) for _, b in s)
        rp = sum(a["rounds"] for a, _ in s); rh = sum(b["rounds"] for _, b in s)
        mp = sum(a["decode_ms"] for a, _ in s); mh = sum(b["decode_ms"] for _, b in s)
        r[k] = dict(n=len(s), tok_P=tp, tok_H=th, rounds_P=rp, rounds_H=rh, tpr_P=tp / rp if rp else 0, tpr_H=th / rh if rh else 0,
                    mspt_P=mp / tp if tp else 0, mspt_H=mh / th if th else 0, mspr_P=mp / rp if rp else 0, mspr_H=mh / rh if rh else 0)
    return r
def fmt(k, s):
    a, m = s["all"], s["same"]
    return ("%s: all %d spec requests: tokens/round P %.3f H %.3f (H/P %.4f); ms/token P %.4f H %.4f (H/P %.4f); ms/round P %.3f H %.3f"
            " | identical outputs %d requests, %d tokens: rounds P %d H %d (H/P %.4f)" % (
            k, a["n"], a["tpr_P"], a["tpr_H"], a["tpr_H"] / a["tpr_P"] if a["tpr_P"] else 0, a["mspt_P"], a["mspt_H"],
            a["mspt_H"] / a["mspt_P"] if a["mspt_P"] else 0, a["mspr_P"], a["mspr_H"], m["n"], m["tok_P"], m["rounds_P"], m["rounds_H"],
            m["rounds_H"] / m["rounds_P"] if m["rounds_P"] else 0))
S = stats(list(zip(RP, RH)))
print("ACC", fmt("ALL", S))
if paired:
    for c in ("dec32K", "dec200K", "greedy", "think"):
        print("CLASS", fmt(c, stats([(a, b) for a, b, k in zip(RP, RH, cls) if k == c])))
a, m = S["all"], S["same"]
rr = m["rounds_H"] / m["rounds_P"] if m["rounds_P"] else None
tr = a["tpr_H"] / a["tpr_P"] if a["tpr_P"] else None
mr = a["mspt_H"] / a["mspt_P"] if a["mspt_P"] else None
acc1 = paired and m["n"] >= 20 and rr is not None and rr <= 0.97
acc2 = paired and tr is not None and mr is not None and tr >= 1.03 and mr <= 0.97
print("ACC1", "PASS" if acc1 else "FAIL", "rounds H/P on identical outputs %s (limit 0.97)" % (rr and round(rr, 4)))
print("ACC2", "PASS" if acc2 else "FAIL", "tokens/round H/P %s (limit 1.03), ms/token H/P %s (limit 0.97)" % (tr and round(tr, 4), mr and round(mr, 4)))
EQ = {(a, md): {x["id"]: x for x in lines(os.path.join(q, "eq_%s_%s.jsonl" % (md, a)))} for a in "PH" for md in ("greedy", "think")}
gp, gh = EQ[("P", "greedy")], EQ[("H", "greedy")]
ids = sorted(set(gp) & set(gh))
pa = sum(gp[i]["grade"] == "pass" for i in ids); ph = sum(gh[i]["grade"] == "pass" for i in ids)
b = sum(gp[i]["grade"] == "pass" and gh[i]["grade"] != "pass" for i in ids); c = sum(gh[i]["grade"] == "pass" and gp[i]["grade"] != "pass" for i in ids)
same = sum(gp[i]["content_sha"] == gh[i]["content_sha"] for i in ids)
eq1 = len(ids) == 420 and b - c <= 1.64 * math.sqrt(b + c) and ph >= pa - 8
print("EQ1", "PASS" if eq1 else "FAIL", "greedy %d items: pass P %d H %d; b %d c %d (limit %.2f); identical answers %d" % (len(ids), pa, ph, b, c, 1.64 * math.sqrt(b + c), same))
tp_, th_ = EQ[("P", "think")], EQ[("H", "think")]
tids = sorted(set(tp_) & set(th_))
qp = sum(tp_[i]["grade"] == "pass" for i in tids); qh = sum(th_[i]["grade"] == "pass" for i in tids)
eq2 = len(tids) == 105 and qh >= qp - 3
print("EQ2", "PASS" if eq2 else "FAIL", "think %d items: pass P %d H %d; identical answers %d" % (len(tids), qp, qh, sum(tp_[i]["content_sha"] == th_[i]["content_sha"] for i in tids)))
refuted = paired and rr is not None and tr is not None and rr > 0.99 and tr < 1.01
print("A0", "CONFIRMED" if acc1 and acc2 else ("REFUTED" if refuted else "INCONCLUSIVE"))
json.dump({"paired": paired, "all": S, "classes": {c: stats([(x, y) for x, y, k in zip(RP, RH, cls) if k == c]) for c in ("dec32K", "dec200K", "greedy", "think")} if paired else None,
           "eq1": {"pass_P": pa, "pass_H": ph, "b": b, "c": c, "identical": same}, "eq2": {"pass_P": qp, "pass_H": qh}},
          open(os.path.join(q, "a0_summary.json"), "w"), indent=1)

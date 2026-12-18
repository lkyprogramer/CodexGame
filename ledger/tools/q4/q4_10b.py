"""Q4-10b: the Qwen4 P0 session on the XM v1 jobs that Q4-09 left out at 16K (the 124 KiB E1 windows and the 128 KiB
E3 prompt), cross-checked against XM-02's llama.cpp run. Contract: docs/07_tasks.md, Q4-10 row, v3.0.193 (frozen before
it runs). filter / run / verify come from q4_09.py.
  band  <all.jobs.jsonl> <lo> <cap> <kept.jobs.jsonl> <excluded.json>   jobs with lo < ids + decode + 1 <= cap
  pick  <kept.jobs.jsonl> <inv.jobs.jsonl>                     [longest e1l, shortest e1l, the longest again]
  cmp   <plan dir> <run dir> <llama run dir> <q4-09 run dir>    the frozen gates; writes <run dir>/cmp.json
Gates:
  G1  every kept E1 / E3 job ran and passes xm.verify on the plan restricted to the kept items; no NLL is NaN / Inf.
  G2  every E1 group (e1l/<corpus>/124) within +-5% of llama.cpp's bpb, with a bootstrap interval for the difference.
  G3  per corpus, the mean over positions of (P0 - llama.cpp) at 124 KiB minus the same at 4 KiB <= 0.02 bpb; the
      4 KiB values come from the Q4-09 run on the same binary.
  G4  the longest kept e1l in launches of 37 has the same NLL bits as in launches of 128 (Q4-10a: the session is
      launch-invariant), and a replay after the shortest one has the same bits again.
Report only: E3 phases and common prefix with llama.cpp, peak memory against the qwen4-inspect plan at the run's
capacity, d124 - d28 per corpus.
"""
import json, statistics, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import q4_09  # noqa: E402
from q4_09 import jl, wjl, nll, nonfinite, sub_plan, xm  # noqa: E402

G2_RATIO, G3_SHIFT = 0.05, 0.02


def cmd_band(src, lo, cap, dst, excl):
    lo, cap, kept, out = int(lo), int(cap), [], []
    for j in jl(src):
        n = len(j["ids"]) + j.get("decode_tokens", 0) + 1
        if n > lo:
            (kept if n <= cap else out).append(j)
    wjl(dst, kept)
    json.dump({"lo": lo, "cap": cap, "kept": len(kept), "excluded": [{"item": j["item"], "tokens": len(j["ids"])} for j in out]}, open(excl, "w"), indent=1)
    print("kept", len(kept), "excluded", len(out), "longest kept", max((len(j["ids"]) for j in kept), default=0))
    return 0 if kept else 1


def cmd_pick(src, dst):
    jobs = [j for j in jl(src) if j["kind"] == "e1l"]
    lng = max(jobs, key=lambda j: len(j["ids"]))
    sht = min(jobs, key=lambda j: len(j["ids"]))
    wjl(dst, [lng, sht, lng])
    print("invariance jobs", lng["item"], len(lng["ids"]), sht["item"], len(sht["ids"]))


def shifts(items, p0, ll, ctx_a, ctx_b):
    """Per corpus: per position, (P0 - llama) bpb at ctx_b KiB minus the same at ctx_a KiB."""
    out = {}
    for corpus in ("en", "zh"):
        per = {}
        for iid, it in items.items():
            if it["kind"] == "e1l" and it["corpus"] == corpus and iid in ll and iid in p0:
                q0, ql = p0[iid]["receipt"]["quality"], ll[iid]["receipt"]["quality"]
                per.setdefault(it["position"], {})[it["context"] // 1024] = (q0["nll_nats"] - ql["nll_nats"]) / xm.LN2 / q0["scored_bytes"]
        s = [v[ctx_b] - v[ctx_a] for v in per.values() if ctx_a in v and ctx_b in v]
        out[corpus] = {"positions": len(s), "mean_shift_bpb": statistics.mean(s) if s else None, "shifts": [round(x, 5) for x in s]}
    return out


def cmd_cmp(plan_dir, run_dir, llama_dir, q409_dir):
    R, L, Q9 = Path(run_dir), Path(llama_dir), Path(q409_dir)
    sub = sub_plan(plan_dir, R / "e1.kept.jobs.jsonl")
    p0 = {r["item"]: r for r in jl(R / "e1.jsonl")} if (R / "e1.jsonl").exists() else {}
    res = {"contract": "Q4-10b v3.0.193", "thresholds": {"g2_ratio": G2_RATIO, "g3_shift_bpb": G3_SHIFT, "g4": "bitwise"}}
    v1 = xm.verify(sub, list(p0.values())) if p0 else ["e1.jsonl missing"]
    e3p = R / "e3.jsonl"
    v3 = xm.verify(sub_plan(plan_dir, R / "e3.kept.jobs.jsonl"), jl(e3p)) if e3p.exists() else ["e3.jsonl missing"]
    inv = jl(R / "inv.jsonl") if (R / "inv.jsonl").exists() else []
    nf1, nfi = nonfinite(p0.values()), nonfinite(inv)
    res["g1"] = {"pass": not v1 and not v3 and nf1 == 0 and nfi == 0 and len(inv) == 3, "e1_items": len(p0), "nonfinite_e1": nf1,
                 "nonfinite_inv": nfi, "e1_problems": v1[:20], "e3_problems": v3[:20],
                 "excluded": {s: json.load(open(R / ("%s.excluded.json" % s))) for s in ("e1", "e3")}}
    lp = L / "e1.jsonl"
    if not lp.exists() or not (Q9 / "e1.jsonl").exists():
        res["g2"] = res["g3"] = {"pass": None, "why": "no llama.cpp E1 at %s or no Q4-09 E1 at %s" % (lp, Q9)}
    else:
        allp = json.loads((Path(plan_dir) / "plan.json").read_text())
        items = {i["id"]: i for i in allp["items"]}
        lla = {r["item"]: r for r in jl(lp)}
        ll = [lla[i] for i in p0 if i in lla]
        nfl = nonfinite(ll)
        tab = xm.bpb_table(sub, ll, list(p0.values()))
        bad = {g: r for g, r in tab.items() if "a" in r and "b" in r and abs(r["b"] / r["a"] - 1) > G2_RATIO}
        res["g2"] = {"pass": bool(p0) and nf1 == 0 and nfl == 0 and not bad and all("b_minus_a" in r for r in tab.values()),
                     "table": tab, "outside": sorted(bad), "nonfinite_llama": nfl}
        both = dict(p0)
        both.update({r["item"]: r for r in jl(Q9 / "e1.jsonl") if r["item"] not in p0})
        nf9 = nonfinite(both.values())
        g3 = shifts(items, both, lla, 4, 124)
        res["g3"] = {"pass": nf9 == 0 and nfl == 0 and all(v["positions"] > 0 and v["mean_shift_bpb"] <= G3_SHIFT for v in g3.values()), **g3}
        res["report_d124_minus_d28"] = shifts(items, both, lla, 28, 124)
    if len(inv) == 3 and inv[0]["item"] in p0:
        a, b, c = nll(p0[inv[0]["item"]]), nll(inv[0]), nll(inv[2])
        d = [abs(x - y) for x, y in zip(a, b) if x is not None and y is not None]
        res["g4"] = {"pass": nf1 == 0 and nfi == 0 and a == b and b == c, "item": inv[0]["item"], "tokens": len(a),
                     "bitwise_37_vs_128": a == b, "replay_bitwise": b == c, "max_abs_37_vs_128": max(d) if d else None,
                     "differ_37_vs_128": sum(1 for x, y in zip(a, b) if x != y)}
    else:
        res["g4"] = {"pass": False, "why": "invariance runs missing"}
    rep3 = []
    if e3p.exists():
        l3 = {r["item"]: r for r in jl(L / "e3.r1.jsonl")} if (L / "e3.r1.jsonl").exists() else {}
        for r in jl(e3p):
            ph = {p["phase"]: p["ms"] for p in r["receipt"].get("phases", [])}
            o, lo = r.get("output_ids", []), l3.get(r["item"], {}).get("output_ids", [])
            common = next((i for i, (x, y) in enumerate(zip(o, lo)) if x != y), min(len(o), len(lo)))
            rep3.append({"item": r["item"], "prompt_tokens": r["receipt"]["workload"]["prompt_tokens"], "phases_ms": ph,
                         "common_prefix_with_llama": common if lo else None})
    peak = {f.name: max([int(x) for x in f.read_text().split() if x.isdigit()] or [0]) for f in R.glob("*.mem")}
    plan = {}
    for f in R.glob("plan_*.json"):
        try:
            m = json.loads(f.read_text())["memory_plans"][0]
            plan[f.name] = {"profile": m["profile"], "capacity": m["capacity"], "chunk": m["prefill_chunk"],
                            "device_total_mib": round(m["device_total_gib"] * 1024, 1), "headroom_mib": round(m["headroom_mib"], 1)}
        except (ValueError, KeyError, IndexError):
            plan[f.name] = None
    res["report"] = {"e3": rep3, "peak_mib": peak, "plan": plan}
    ok = [res[g]["pass"] for g in ("g1", "g2", "g3", "g4")]
    res["verdict"] = "PASS" if all(x is True for x in ok) else ("BLOCKED" if None in ok and False not in ok else "FAIL")
    json.dump(res, open(R / "cmp.json", "w"), indent=1)
    for g in ("g1", "g2", "g3", "g4"):
        print(g, res[g]["pass"])
    print("verdict", res["verdict"])


if __name__ == "__main__":
    cmd, args = sys.argv[1], sys.argv[2:]
    f = {"band": cmd_band, "pick": cmd_pick, "cmp": cmd_cmp}[cmd]
    sys.exit(f(*args) or 0)

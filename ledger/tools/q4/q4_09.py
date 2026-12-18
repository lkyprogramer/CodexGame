"""Q4-09: the Qwen4 P0 session (astral xm-score, ASTRAL_Q4_PROFILE=P0) on the XM v1 plan, cross-checked against
XM-02's llama.cpp results. Contract: docs/07_tasks.md, Q4 M1 row, v3.0.183.
  filter  <all.jobs.jsonl> <cap> <kept.jobs.jsonl> <excluded.json>    jobs of at most cap tokens (ids + decode + 1)
  pick    <kept.jobs.jsonl> <inv.jobs.jsonl>                          [longest e1l, first e1s, the same e1l again]
  run     <binary> <model> <jobs.jsonl> <out.jsonl> <asset sha> <commit> <tokenizer> [tmax]
  verify  <plan dir> <kept.jobs.jsonl> <out.jsonl>                    xm.verify on the plan restricted to the kept items
  cmp     <plan dir> <run dir> <llama run dir>                        the frozen gates; writes <run dir>/cmp.json
"""
import hashlib, json, math, os, statistics, subprocess, sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "xm"))
import xm  # noqa: E402

PROF = "qwen4/astral/P0"
G2_RATIO, G3_SHIFT, G4_MAX, G4_MEAN, G4_REPLAY = 0.05, 0.02, 0.05, 1e-3, 1e-6


def jl(path):
    return [json.loads(l) for l in Path(path).read_text().splitlines() if l.strip()]


def wjl(path, rows):
    Path(path).write_text("".join(json.dumps(r) + "\n" for r in rows))


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def cmd_filter(src, cap, dst, excl):
    cap, kept, out = int(cap), [], []
    for j in jl(src):
        (kept if len(j["ids"]) + j.get("decode_tokens", 0) + 1 <= cap else out).append(j)
    wjl(dst, kept)
    json.dump({"cap": cap, "kept": len(kept), "excluded": [{"item": j["item"], "tokens": len(j["ids"])} for j in out]}, open(excl, "w"), indent=1)
    print("kept", len(kept), "excluded", len(out), "longest kept", max(len(j["ids"]) for j in kept))


def cmd_pick(src, dst):
    jobs = jl(src)
    lng = max((j for j in jobs if j["kind"] == "e1l"), key=lambda j: len(j["ids"]))
    sht = next(j for j in jobs if j["kind"] == "e1s")
    wjl(dst, [lng, sht, lng])
    print("invariance jobs", lng["item"], len(lng["ids"]), sht["item"], len(sht["ids"]))


def cmd_run(binary, model, jobs, out, asha, commit, tok, tmax=None):
    penv = xm.CONTRACT["profiles"][PROF]["env"]
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ASTRAL_", "XM_"))}
    env.update(penv)
    env.update({"XM_ENGINE_COMMIT": commit, "XM_BINARY_SHA256": sha(binary), "XM_MODEL_ID": penv["XM_MODEL"], "XM_ASSET_SHA256": asha,
                "XM_PROFILE": PROF, "XM_TOKENIZER_SHA256": sha(tok)})
    if tmax:
        env["ASTRAL_Q4_TMAX"] = str(tmax)
    smi = subprocess.Popen(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits", "-lms", "1000"],
                           stdout=open(out + ".mem", "w"), stderr=subprocess.DEVNULL)
    t0 = time.time()
    try:
        rc = subprocess.run([binary, "xm-score", model, jobs, out], env=env).returncode
    finally:
        smi.terminate()
        smi.wait()
    mem = [int(x) for x in open(out + ".mem").read().split() if x.isdigit()]
    print("rc", rc, "seconds", round(time.time() - t0), "peak_mib", max(mem) if mem else None, flush=True)
    return rc


def sub_plan(plan_dir, kept_path):
    plan = json.loads((Path(plan_dir) / "plan.json").read_text())
    keep = {j["item"] for j in jl(kept_path)}
    sub = dict(plan)
    sub["items"] = [i for i in plan["items"] if i["id"] in keep]
    return sub


def cmd_verify(plan_dir, kept_path, out):
    p = xm.verify(sub_plan(plan_dir, kept_path), jl(out))
    print("verified" if not p else "%d problem(s)" % len(p))
    for q in p[:40]:
        print("  " + q)
    return 1 if p else 0


def nll(row):
    return row["token_nll"]


def nonfinite(rows):
    """NaN / Inf / missing NLLs: counted before any max() (which would skip a NaN)."""
    return sum(1 for r in rows for x in nll(r) if x is None or not math.isfinite(x))


def cmd_cmp(plan_dir, run_dir, llama_dir):
    R, L = Path(run_dir), Path(llama_dir)
    sub = sub_plan(plan_dir, R / "e1.kept.jobs.jsonl")
    items = {i["id"]: i for i in sub["items"]}
    p0 = {r["item"]: r for r in jl(R / "e1.jsonl")}
    res = {"contract": "Q4-09 v3.0.183", "thresholds": {"g2_ratio": G2_RATIO, "g3_shift_bpb": G3_SHIFT, "g4_max": G4_MAX, "g4_mean": G4_MEAN, "g4_replay": G4_REPLAY}}
    # G1: completion and verification (e1 subset, e3)
    v1 = xm.verify(sub, list(p0.values()))
    e3p = R / "e3.jsonl"
    v3 = xm.verify(sub_plan(plan_dir, R / "e3.kept.jobs.jsonl"), jl(e3p)) if e3p.exists() else ["e3.jsonl missing"]
    inv = jl(R / "inv.jsonl")
    nf1, nfi = nonfinite(p0.values()), nonfinite(inv)
    res["g1"] = {"pass": not v1 and not v3 and nf1 == 0 and nfi == 0, "e1_items": len(p0), "nonfinite_e1": nf1, "nonfinite_inv": nfi, "e1_problems": v1[:20], "e3_problems": v3[:20],
                 "excluded": {s: json.load(open(R / ("%s.excluded.json" % s))) for s in ("e1", "e3")}}
    # G2 / G3 against llama.cpp
    lp = L / "e1.jsonl"
    if not lp.exists():
        res["g2"] = res["g3"] = {"pass": None, "why": "no llama.cpp E1 at %s" % lp}
    else:
        ll = [r for r in jl(lp) if r["item"] in items]
        nfl = nonfinite(ll)
        tab = xm.bpb_table(sub, ll, list(p0.values()))
        bad = {g: r for g, r in tab.items() if "a" in r and "b" in r and abs(r["b"] / r["a"] - 1) > G2_RATIO}
        res["g2"] = {"pass": nf1 == 0 and nfl == 0 and not bad and all("b_minus_a" in r for r in tab.values()), "table": tab, "outside": sorted(bad),
                     "nonfinite_llama": nfl}
        lm = {r["item"]: r for r in ll}
        g3 = {}
        for corpus in ("en", "zh"):
            per = {}
            for iid, it in items.items():
                if it["kind"] == "e1l" and it["corpus"] == corpus and iid in lm and iid in p0:
                    q0, ql = p0[iid]["receipt"]["quality"], lm[iid]["receipt"]["quality"]
                    d = (q0["nll_nats"] - ql["nll_nats"]) / xm.LN2 / q0["scored_bytes"]
                    per.setdefault(it["position"], {})[it["context"] // 1024] = d
            shifts = [v[28] - v[4] for v in per.values() if 4 in v and 28 in v]
            g3[corpus] = {"positions": len(shifts), "mean_shift_bpb": statistics.mean(shifts) if shifts else None,
                          "shifts": [round(s, 5) for s in shifts], "per_position": per}
        res["g3"] = {"pass": nf1 == 0 and nfl == 0 and all(v["positions"] > 0 and v["mean_shift_bpb"] <= G3_SHIFT for v in g3.values()), **g3}
    # G4: chunk invariance (launches of 37) and replay after reset
    a, b = nll(p0[inv[0]["item"]]), nll(inv[0])
    d = [abs(x - y) for x, y in zip(a, b)]
    rep = [abs(x - y) for x, y in zip(nll(inv[0]), nll(inv[2]))]
    res["g4"] = {"pass": nf1 == 0 and nfi == 0 and len(a) == len(b) and max(d) <= G4_MAX and statistics.mean(d) <= G4_MEAN and max(rep) <= G4_REPLAY,
                 "item": inv[0]["item"], "tokens": len(a), "max_abs": max(d), "mean_abs": statistics.mean(d),
                 "replay_max_abs": max(rep), "replay_bitwise": nll(inv[0]) == nll(inv[2])}
    # report only: E3 timings and outputs, memory
    rep3 = []
    if e3p.exists():
        l3 = {r["item"]: r for r in jl(L / "e3.r1.jsonl")} if (L / "e3.r1.jsonl").exists() else {}
        for r in jl(e3p):
            ph = {p["phase"]: p["ms"] for p in r["receipt"].get("phases", [])}
            o, lo = r.get("output_ids", []), l3.get(r["item"], {}).get("output_ids", [])
            common = next((i for i, (x, y) in enumerate(zip(o, lo)) if x != y), min(len(o), len(lo)))
            rep3.append({"item": r["item"], "prompt_tokens": r["receipt"]["workload"]["prompt_tokens"], "phases_ms": ph,
                         "common_prefix_with_llama": common if lo else None})
    res["report"] = {"e3": rep3, "peak_mib": {f.name: max([int(x) for x in f.read_text().split() if x.isdigit()] or [0]) for f in R.glob("*.mem")}}
    ok = [res[g]["pass"] for g in ("g1", "g2", "g3", "g4")]
    res["verdict"] = "PASS" if all(x is True for x in ok) else ("BLOCKED" if None in ok and False not in ok else "FAIL")
    json.dump(res, open(R / "cmp.json", "w"), indent=1)
    for g in ("g1", "g2", "g3", "g4"):
        print(g, res[g]["pass"])
    print("verdict", res["verdict"])


if __name__ == "__main__":
    cmd, args = sys.argv[1], sys.argv[2:]
    f = {"filter": cmd_filter, "pick": cmd_pick, "run": cmd_run, "verify": cmd_verify, "cmp": cmd_cmp}[cmd]
    sys.exit(f(*args) or 0)

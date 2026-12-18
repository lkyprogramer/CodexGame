#!/usr/bin/env python3
"""LQ-P00 profile ledger (queue 2026-12-06j, v3.0.212): checks and the waterfall table.

Per config in CONFIGS (context s: Q4-11 a1, 51 ids; l: the first 16,000 ids of R01's l16; T 1 = the trunk, 2, 3; d: the
trunk with the DFlash2 draft attached, which adds a propose phase):
A1_<c>, A2_<c> are `astral qwen4-prof` without a profiler, B_<c> the same under nsys (--trace=cuda), L_<c> the ledger
lq_p00_ledger.py made of B_<c>.
  runs      rcs == "0" and one rc=0 line per run in STATUS (A1, A2, B, ledger per config)
  receipts  A1, A2 and B agree on the phases (name, rows, tokens, launches), prompt tokens and visits (40 / 56 / 72);
            the loop receipt has the config's T (none for T 1); a draft receipt (block 8) exactly on the d configs, and a
            propose phase there; the verify widths are WIDTHS; the memory ledger matches
  repro     per measured phase, A1's and A2's wall time per token within REPRO (10%) of each other: the ledger ranks
            where the time goes, the clocks are not locked (BLOCKED), so it asks for repeatability, not a speed claim.
            UNGATED phases are reported but not gated: `warm` is one launch that allocates the snapshot buffers (61
            cuMemAlloc), there only to keep that out of verify_1 (v3.0.214: queue 2026-12-06j failed on it alone, 18-22%
            in s2, l1, l2; the threshold is unchanged)
  ledger    L_<c> has no errors (its timeline split into exactly these phases)
Report (the ledger itself): per config and phase, production ms per token and per launch (mean of A1, A2); from the
profiled run the device busy share, idle ms per launch and device ms per launch by class; per class the ratio of
verify_k to verify_1 per launch (how each class grows with rows); host peak RSS; ledger.md is the same as a table.
usage: lq_p00_check.py QUEUE_DIR --rcs N [--out FILE]
"""
import json, os, re, sys

CONFIGS = {"s1": ("s", 1, False), "s2": ("s", 2, False), "s3": ("s", 3, False), "l1": ("l", 1, False), "l2": ("l", 2, False), "l3": ("l", 3, False),
           "s1d": ("s", 1, True), "l1d": ("l", 1, True)}
WIDTHS = (1, 2, 3, 5, 8)  # verify rows: k = 0, 1, 2, 4, 7 drafts
VISITS = {1: 40, 2: 56, 3: 72}
PROMPT = {"s": 51, "l": 16000}
REPRO = 0.10
UNGATED = ("warm",)
KEYS = ("name", "rows", "tokens", "launches")


def jload(path):
    with open(path) as f:
        return json.load(f)


def check_config(q, c):
    ctx, t, dr = CONFIGS[c]
    errs, rep = [], {}
    try:
        runs = {r: jload(os.path.join(q, "%s_%s.json" % (r, c))) for r in ("A1", "A2", "B")}
        led = jload(os.path.join(q, "L_%s.json" % c))
    except (OSError, ValueError) as e:
        return ["receipts: %r" % e], rep
    shape = {r: [tuple(p.get(k) for k in KEYS) for p in j["phases"]] for r, j in runs.items()}
    if len(set(map(tuple, shape.values()))) != 1:
        errs.append("A1, A2 and B differ in their phases")
    for r, j in runs.items():
        lp = j.get("loop")
        if j.get("prompt_tokens") != PROMPT[ctx] or j.get("visits") != VISITS[t] or (lp is None) != (t == 1) or (lp is not None and lp.get("passes") != t):
            errs.append("%s: prompt %r, visits %r, loop %r" % (r, j.get("prompt_tokens"), j.get("visits"), lp))
        if (j.get("memory") or {}).get("ledger_match") is not True:
            errs.append("%s: ledger_match is not true" % r)
        names = [p.get("name") for p in j.get("phases", [])]
        d = j.get("draft")
        if (d is not None) != dr or (dr and (d.get("block") != 8 or "propose" not in names)) or (not dr and "propose" in names):
            errs.append("%s: draft %r, phases %s" % (r, d, names))
        if [p.get("rows") for p in j.get("phases", []) if str(p.get("name")).startswith("verify_")] != list(WIDTHS):
            errs.append("%s: verify widths %s" % (r, names))
    if led.get("errors"):
        errs.append("ledger: %s" % led["errors"])
    a1, a2 = runs["A1"]["phases"], runs["A2"]["phases"]
    phases = []
    for i, (x, y) in enumerate(zip(a1, a2)):
        px, py = x["wall_ms"] / max(1, x["tokens"]), y["wall_ms"] / max(1, y["tokens"])
        d = abs(px - py) / max(px, py)
        if d > REPRO and x["name"] not in UNGATED:
            errs.append("%s: A1 %.3f / A2 %.3f ms per token (%.1f%%)" % (x["name"], px, py, 100 * d))
        lp = (led.get("phases") or [None] * len(a1))[i] or {}
        la = max(1, x["launches"])
        phases.append({"name": x["name"], "rows": x["rows"], "tokens": x["tokens"], "launches": x["launches"],
                       "ms_per_token": (px + py) / 2, "ms_per_launch": (x["wall_ms"] + y["wall_ms"]) / 2 / la, "repro": d,
                       "profiled": {"busy_share": lp.get("busy_share"), "idle_ms_per_launch": (lp.get("idle_ms") or 0) / la, "kernels_per_launch": (lp.get("kernels") or 0) / la,
                                    "class_ms_per_launch": {k: v / la for k, v in (lp.get("classes_ms") or {}).items()}}})
    v1 = next((p for p in phases if p["name"] == "verify_1"), None)
    for p in phases:
        if v1 and p["name"].startswith("verify_"):
            base = v1["profiled"]["class_ms_per_launch"]
            p["profiled"]["class_vs_verify_1"] = {k: v / base[k] for k, v in p["profiled"]["class_ms_per_launch"].items() if base.get(k)}
    rep = {"phases": phases, "host_rss_kb": runs["A1"].get("host_rss_kb"), "memory_used": (runs["A1"].get("memory") or {}).get("used"),
           "capacity": runs["A1"].get("capacity"), "snapshot_bytes": runs["A1"].get("snapshot_bytes")}
    return errs, rep


def table(res):
    out = ["| config | phase | rows | ms/token | ms/launch | busy | idle ms/launch | kernels/launch | top classes (ms/launch) |", "|---|---|---|---|---|---|---|---|---|"]
    for c, r in res["configs"].items():
        for p in r.get("phases", []):
            pr = p["profiled"]
            top = ", ".join("%s %.2f" % kv for kv in sorted(pr["class_ms_per_launch"].items(), key=lambda kv: -kv[1])[:4])
            out.append("| %s | %s | %s | %.3f | %.2f | %s | %.2f | %.0f | %s |" % (c, p["name"], p["rows"], p["ms_per_token"], p["ms_per_launch"],
                       "%.0f%%" % (100 * pr["busy_share"]) if pr["busy_share"] is not None else "-", pr["idle_ms_per_launch"], pr["kernels_per_launch"], top))
    return "\n".join(out) + "\n"


def check(q, rcs):
    res, ok = {"configs": {}}, rcs == "0"
    for c in CONFIGS:
        errs, rep = check_config(q, c)
        res["configs"][c] = {"errors": errs, **rep}
        ok &= not errs
    try:
        with open(os.path.join(q, "STATUS")) as f:
            st = f.read()
    except OSError:
        st = ""
    lines = re.findall(r" ((?:A1|A2|B|ledger) [sl][123]d?) rc=(\d+)", st)
    want = sorted("%s %s" % (r, c) for r in ("A1", "A2", "B", "ledger") for c in CONFIGS)
    runs_ok = sorted(x for x, _ in lines) == want and all(v == "0" for _, v in lines)
    res["runs"] = {"rcs": rcs, "lines": len(lines), "nonzero": [x for x, v in lines if v != "0"], "ok": runs_ok}
    ok &= runs_ok
    res["verdict"] = "PASS" if ok else "FAIL"
    return res


def main():
    args = sys.argv[1:]
    opt = {}
    for k in ("--rcs", "--out"):
        if k in args:
            i = args.index(k)
            opt[k] = args[i + 1]
            del args[i:i + 2]
    res = check(args[0], opt.get("--rcs", ""))
    text = json.dumps(res, indent=1, sort_keys=True)
    out = opt.get("--out")
    if out:
        with open(os.path.join(os.path.dirname(out) or ".", "ledger.md"), "w") as f:
            f.write(table(res))
        tmp = out + ".tmp"
        with open(tmp, "w") as f:
            f.write(text + "\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, out)
    print(text)
    print(res["verdict"])
    return 0 if res["verdict"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())

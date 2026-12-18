#!/usr/bin/env python3
"""XB-01 report for queue 2026-12-07f (v3.0.236): validity checks and the same-standard tables.

Usage: xb01_report.py <queue dir> <qwen4 needle jsonl> <out prefix> [<inkling needle jsonl>]     writes <out>.json and
<out>.md; last line "VALID yes|no" (exit 0 / 1). The Qwen4 needle results are M2a's (queue 2026-12-07e H_k.jsonl: the
same binary, arm, server, tool and cases); Inkling's default to <queue dir>/HI.jsonl (v3.0.240: HI2.jsonl, the rerun
with T44's 1,024-token budget).

Validity (any miss makes the run invalid; nothing else is judged): every request status 200, finish "length",
completion_tokens == max_tokens (256, ignore_eos), prompt_tokens == the ids sent, 3 rounds per case; 28 needle cases
per engine, all fitted, every answer finished ("stop": v3.0.240, an answer cut at max_tokens says nothing about
retrieval; the first report missed this). Per (matrix, L, engine, mode) the medians over rounds of: TTFT, prefill tok/s (prompt tokens /
TTFT), decode ms per returned token after the first, end-to-end; the peak memory over the requests' windows
(nvidia-smi samples); for the same-text matrix also input KB/s (text bytes / TTFT) and output bytes/s. Inkling's
same-text prompts are its same-token prompts (the text is defined by Inkling's ids), so its tok rows fill both
matrices. Spec speedup = plain / spec decode ms per token of the same engine and prompt. The v3.0.235 rule (P0 vs P1
for short requests): per prompt the median end-to-end of each server, d = (P1 - P0) / P0, mean of d with a bootstrap
95% interval over the prompts (2,000 resamples, seed 17); short requests switch to P0 only if the lower end is above 0.
"""
import json
import os
import random
import statistics
import sys
import time

SESSIONS = {"I1": "inkling", "I2": "inkling", "Q1": "qwen4", "Q2": "qwen4"}
MAX_TOKENS = 256
ROUNDS = 3
NEEDLE_CASES = 28
FENCE = chr(96) * 3


def lines(p):
    with open(p) as f:
        return [json.loads(l) for l in f if l.strip()]


def smi(p):
    """nvidia-smi csv rows "YYYY/MM/DD HH:MM:SS.mmm, MiB" (local time, as time.time) -> [(unix s, MiB)]."""
    out = []
    if not os.path.exists(p):
        return out
    with open(p) as f:
        for l in f:
            try:
                ts, mib = [x.strip() for x in l.split(",")]
                day, frac = ts.split(".")
                out.append((time.mktime(time.strptime(day, "%Y/%m/%d %H:%M:%S")) + float("0." + frac), int(mib)))
            except ValueError:
                continue
    return out


def peak(samples, a, b):
    v = [m for t, m in samples if a <= t <= b]
    return max(v) if v else None


def check(q):
    errs, rows, manifest = [], [], None
    for name, engine in sorted(SESSIONS.items()):
        p, cases_p = os.path.join(q, name + ".jsonl"), os.path.join(q, name + ".cases.json")
        if not os.path.exists(p) or not os.path.exists(cases_p):
            errs.append("%s: no results" % name)
            continue
        with open(cases_p) as f:
            cases = {c["tag"]: c for c in json.load(f)}
        if manifest is None and cases:
            with open(os.path.join(os.path.dirname(next(iter(cases.values()))["ids"]), "manifest.json")) as f:
                manifest = json.load(f)
        samples = smi(os.path.join(q, name + ".smi.csv"))
        got = lines(p)
        for tag in cases:
            n = sum(1 for r in got if r["tag"] == tag)
            if n != ROUNDS:
                errs.append("%s %s: %d rounds" % (name, tag, n))
        for r in got:
            bad = [k for k, ok in (("status", r.get("status") == 200), ("finish", r.get("finish") == "length"),
                                   ("tokens", r.get("completion_tokens") == MAX_TOKENS),
                                   ("prompt", r.get("prompt_tokens") == r.get("prompt_ids")),
                                   ("timing", bool(r.get("ttft_s")) and bool(r.get("decode_s")))) if not ok]
            if bad:
                errs.append("%s %s r%s: %s %s" % (name, r.get("tag"), r.get("round"), ",".join(bad), r.get("error", "")))
                continue
            tb = manifest["files"].get(os.path.basename(cases[r["tag"]]["ids"]), {}).get("text_bytes")
            rows.append(dict(r, engine=engine, session=name, peak_mib=peak(samples, r["t_send"], r["t_end"]), text_bytes=tb))
    return errs, rows


def table(rows):
    agg = {}
    for r in rows:
        mat, rest = r["tag"][:3], r["tag"][3:]
        L, mode = rest.split(".")
        for m in (("tok", "txt") if r["engine"] == "inkling" else (mat,)):
            agg.setdefault((m, r["engine"], int(L), mode), []).append(r)
    out = {}
    for (m, eng, L, mode), rs in sorted(agg.items()):
        med = lambda k: statistics.median(x[k] for x in rs)
        dm = med("decode_ms_per_token")
        row = {"rounds": len(rs), "prompt_tokens": rs[0]["prompt_tokens"], "ttft_s": med("ttft_s"),
               "prefill_tok_s": statistics.median(x["prompt_tokens"] / x["ttft_s"] for x in rs), "decode_ms_per_token": dm,
               "decode_tok_s": 1e3 / dm, "e2e_s": med("e2e_s"), "peak_mib": max((x["peak_mib"] or 0) for x in rs) or None}
        if m == "txt" and rs[0]["text_bytes"]:
            row["text_bytes"] = rs[0]["text_bytes"]
            row["input_kb_s"] = statistics.median(x["text_bytes"] / 1024 / x["ttft_s"] for x in rs)
            row["output_bytes_s"] = statistics.median(x["output_bytes"] / x["decode_s"] for x in rs)
        out.setdefault(m, {}).setdefault(str(L), {}).setdefault(eng, {})[mode] = row
    for m in out.values():
        for by_eng in m.values():
            for v in by_eng.values():
                if "plain" in v and "spec" in v:
                    v["spec_speedup"] = v["plain"]["decode_ms_per_token"] / v["spec"]["decode_ms_per_token"]
    return out


def p_rule(q):
    res = {}
    for arm in ("P0", "P1"):
        p = os.path.join(q, arm + ".jsonl")
        if not os.path.exists(p):
            return {"error": "%s missing" % arm}
        by = {}
        for r in lines(p):
            if r.get("status") == 200 and r.get("completion_tokens") == MAX_TOKENS:
                by.setdefault(r["tag"], []).append(r["e2e_s"])
        res[arm] = {t: statistics.median(v) for t, v in by.items() if len(v) == ROUNDS}
    prompts = sorted(set(res["P0"]) & set(res["P1"]))
    if len(prompts) != 6:
        return {"error": "%d paired prompts (want 6)" % len(prompts), "medians": res}
    d = [(res["P1"][p] - res["P0"][p]) / res["P0"][p] for p in prompts]
    rng = random.Random(17)
    boots = sorted(statistics.mean(d[rng.randrange(len(d))] for _ in d) for _ in range(2000))
    return {"prompts": prompts, "d": dict(zip(prompts, d)), "mean": statistics.mean(d), "ci95": [boots[50], boots[1949]],
            "switch_short_to_p0": boots[50] > 0, "medians": res}


def needles(paths):
    out, errs = {}, []
    for eng, p in paths:
        if not os.path.exists(p):
            errs.append("%s needle: no results" % eng)
            continue
        rs = lines(p)
        if len(rs) != NEEDLE_CASES:
            errs.append("%s needle: %d cases (want %d)" % (eng, len(rs), NEEDLE_CASES))
        if not all(r.get("fit_ok") for r in rs):
            errs.append("%s needle: %d cases not fitted" % (eng, sum(not r.get("fit_ok") for r in rs)))
        if not all(r.get("finish") == "stop" for r in rs):
            errs.append("%s needle: %d answers did not finish (cut at max_tokens)" % (eng, sum(r.get("finish") != "stop" for r in rs)))
        for r in rs:
            c = out.setdefault(eng, {}).setdefault(str(r["tokens_target"]), {}).setdefault(r["mode"], [0, 0])
            c[0] += int(bool(r["found"]))
            c[1] += 1
    return errs, out


def md(res):
    f = lambda x, k, fmt: (fmt % x[k]) if x and x.get(k) is not None else "-"
    o = ["# XB-01 (queue 2026-12-07f)", "", "valid: %s" % ("yes" if res["valid"] else "no: " + "; ".join(res["errors"][:10])), ""]
    for m, title in (("tok", "same token count"), ("txt", "same text (the text of Inkling's first L tokens)")):
        head = "| L | engine | prompt tokens | TTFT s | prefill tok/s | plain ms/token | spec ms/token | spec speedup | peak MiB |"
        o += ["## " + title, "", head + (" input KB/s |" if m == "txt" else ""), "|---" * (10 if m == "txt" else 9) + "|"]
        for L, engs in sorted(res["tables"].get(m, {}).items(), key=lambda x: int(x[0])):
            for eng, v in sorted(engs.items()):
                p, s = v.get("plain"), v.get("spec")
                pk = max([x["peak_mib"] for x in (p, s) if x and x.get("peak_mib")] or [0])
                row = "| %s | %s | %d | %s | %s | %s | %s | %s | %s |" % (
                    L, eng, (p or s)["prompt_tokens"], f(p, "ttft_s", "%.2f"), f(p, "prefill_tok_s", "%.0f"), f(p, "decode_ms_per_token", "%.2f"),
                    f(s, "decode_ms_per_token", "%.2f"), f(v, "spec_speedup", "%.2f"), pk or "-")
                o.append(row + (" %s |" % f(p, "input_kb_s", "%.1f") if m == "txt" else ""))
        o.append("")
    o += ["## needle (found / cases)", "", "| L | engine | single | vt |", "|---|---|---|---|"]
    for eng, tiers in sorted(res["needle"].items()):
        for L, v in sorted(tiers.items(), key=lambda x: int(x[0])):
            o.append("| %s | %s | %d / %d | %d / %d |" % ((L, eng) + tuple(v.get("single", (0, 0))) + tuple(v.get("vt", (0, 0)))))
    if res.get("e1_bpb"):
        o += ["", "## E1 bits per byte (same windows; lower is better)", "", "| group | items | Inkling | Qwen4 | Qwen4 - Inkling | 95% |", "|---|---|---|---|---|---|"]
        for g, v in sorted(res["e1_bpb"]["groups"].items()):
            o.append("| %s | %d | %.4f | %.4f | %+.4f | %+.4f .. %+.4f |" % (g, v["items"], v["inkling"], v["qwen4"], v["qwen4_minus_inkling"], v["ci95"][0], v["ci95"][1]))
    pr = res["p_rule"]
    o += ["", "## P0 / P1 (short requests, the v3.0.235 rule)", "", FENCE, json.dumps({k: pr.get(k) for k in ("mean", "ci95", "switch_short_to_p0", "error")}), FENCE]
    return "\n".join(o) + "\n"


def main(argv):
    if len(argv) not in (3, 4):
        raise SystemExit(__doc__)
    q, q4_needle, out = argv[:3]
    ink_needle = argv[3] if len(argv) == 4 else os.path.join(q, "HI.jsonl")
    errs, rows = check(q)
    nerrs, nd = needles((("inkling", ink_needle), ("qwen4", q4_needle)))
    with open(os.path.join(q, "identity.txt")) as f:
        ident = f.read()
    res = {"identity": ident, "errors": errs + nerrs, "valid": not (errs or nerrs), "tables": table(rows), "needle": nd, "p_rule": p_rule(q)}
    bp = os.path.join(q, "e1_bpb.json")
    if os.path.exists(bp) and os.path.getsize(bp):
        with open(bp) as f:
            res["e1_bpb"] = json.load(f)
    with open(out + ".json", "w") as f:
        json.dump(res, f, indent=1)
    with open(out + ".md", "w") as f:
        f.write(md(res))
    print("VALID " + ("yes" if res["valid"] else "no"))
    return 0 if res["valid"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

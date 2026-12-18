#!/usr/bin/env python3
"""Q4-17 M2b checker for queue 2026-12-07g (v3.0.245; contract: docs/07_tasks.md, Q4-17 card, "M2b 合同").

Usage: q4_17_m2b_check.py <queue dir>     prints the result json; last line "RESULT PASS|FAIL|INCOMPLETE"

  G0  selftest of F: rc 0 and "n / n cases passed" with n >= SELFTEST_MIN
  G1  C0 on a1 a2 a3 l: ka (F) equals k (A, M2a's binary) in plain tokens, spec tokens and every round's numeric fields
      (all but the *_ms timings); kad's plain and spec tokens equal k's plain tokens; spec equal to plain in all three;
      ka has the weight arena and a BF16 draft, kad the weight arena, a Q8_0 draft and the draft arena
  G2  capacity with DFlash2 (kad, T17 docs 32,768 / 65,536 / 131,072 / 204,800): rc 0, every id committed, capacity
      L + 2,048, ledger match, dense q8, kv fp8, draft q8, both arenas; plain tokens equal M2a's L_<L>_k (A, no draft);
      spec tokens equal plain; total - used(end) >= MARGIN_MIB at every tier
  G3  draft Q8_0 acceptance (a1 a2 a3 l): tokens per round of kad >= POOLED_MIN x ka's pooled over the four prompts and
      >= PROMPT_MIN x on each
  G4  service (serve-qwen4 --draft --ctx 206848, kad): the server came up; every request status 200, finish "length",
      256 tokens out, prompt_tokens = the ids; within each prompt, the plain and the three spec texts have the same
      sha256; total (L_204800_kad's memory.total) - the nvidia-smi peak >= MARGIN_MIB
A run that did not start (no .rc file, or rc 98: GPU busy) or a missing input makes the result INCOMPLETE; a run that
failed (rc != 0) or a gate that is missed makes it FAIL. Report only: speeds, rounds, margins, peaks.
"""
import json
import os
import re
import sys

SELFTEST_MIN = 221
MARGIN_MIB = 512
POOLED_MIN = 0.97
PROMPT_MIN = 0.90
PROMPTS = ("a1", "a2", "a3", "l")
TIERS = (32768, 65536, 131072, 204800)
X_TIERS = (163840, 204800)
X_SPEC_ROUNDS = 3
X_TOKENS = 256


class Incomplete(Exception):
    pass


def text(p):
    with open(p) as f:
        return f.read()


def rc(q, stem):
    p = os.path.join(q, stem + ".rc")
    if not os.path.exists(p):
        raise Incomplete("%s: not run" % stem)
    v = int(text(p).strip())
    if v == 98:
        raise Incomplete("%s: GPU busy" % stem)
    return v


def jload(q, name):
    p = os.path.join(q, name)
    if not os.path.exists(p):
        raise Incomplete("%s missing" % name)
    with open(p) as f:
        return json.load(f)


def nids(j):
    return len(j["ids"]) if isinstance(j["ids"], list) else j["ids"]


def numeric(rounds):
    return [{k: v for k, v in r.items() if not k.endswith("_ms")} for r in rounds]


def tpr(j):
    return j["spec"]["produced"] / len(j["spec"]["rounds"])


def arena(v):
    return isinstance(v, list) and len(v) == 2 and all(isinstance(x, int) and x > 0 for x in v)


def margin(j):
    m = j["memory"]
    used = {u["mark"]: u["used"] for u in m["used"]}
    if "end" not in used:
        raise ValueError("no end mark")
    return (m["total"] - used["end"]) / 2 ** 20


def g0(q):
    errs = []
    if rc(q, "K_selftest") != 0:
        errs.append("selftest rc != 0")
    m = re.findall(r"(\d+) / (\d+) cases passed", text(os.path.join(q, "K_selftest.log")))
    if not m or m[-1][0] != m[-1][1] or int(m[-1][1]) < SELFTEST_MIN:
        errs.append("selftest: %r (want n / n, n >= %d)" % (m[-1] if m else None, SELFTEST_MIN))
    return errs, {"cases": m[-1] if m else None}


def short_runs(q):
    out = {}
    for p in PROMPTS:
        for arm in ("k", "ka", "kad"):
            stem = "S_%s_%s" % (p, arm)
            c = rc(q, stem)
            out[(p, arm)] = jload(q, stem + ".json") if c == 0 else c
    return out


def g1(q):
    errs, info = [], {}
    runs = short_runs(q)
    for p in PROMPTS:
        r = {a: runs[(p, a)] for a in ("k", "ka", "kad")}
        bad = [a for a, v in r.items() if not isinstance(v, dict)]
        if bad:
            errs += ["S %s %s rc %r" % (p, a, r[a]) for a in bad]
            continue
        k, ka, kad = r["k"], r["ka"], r["kad"]
        ref = k["plain"]["tokens"]
        row = {"rounds": {a: len(v["spec"]["rounds"]) for a, v in r.items()}}
        for a, v in r.items():
            if v["spec"]["equal_to_plain"] is not True or v["spec"]["tokens"] != v["plain"]["tokens"]:
                errs.append("S %s %s: spec differs from plain" % (p, a))
        if ka["plain"]["tokens"] != ref or ka["spec"]["tokens"] != k["spec"]["tokens"]:
            errs.append("S %s: ka tokens differ from k (A)" % p)
        if numeric(ka["spec"]["rounds"]) != numeric(k["spec"]["rounds"]):
            errs.append("S %s: ka rounds differ from k (A)" % p)
        if kad["plain"]["tokens"] != ref or kad["spec"]["tokens"] != ref:
            errs.append("S %s: kad tokens differ from k (A)" % p)
        if not arena(ka.get("weight_arena")) or ka.get("draft_dense") != "bf16":
            errs.append("S %s ka: weight_arena %r, draft_dense %r" % (p, ka.get("weight_arena"), ka.get("draft_dense")))
        if not arena(kad.get("weight_arena")) or not arena(kad.get("draft_arena")) or kad.get("draft_dense") != "q8":
            errs.append("S %s kad: weight_arena %r, draft_arena %r, draft_dense %r" % (p, kad.get("weight_arena"), kad.get("draft_arena"), kad.get("draft_dense")))
        info[p] = row
    return errs, info


def g2(q):
    errs, info = [], {}
    for L in TIERS:
        stem = "L_%d_kad" % L
        c = rc(q, stem)
        ref = jload(q, os.path.join("ref", "L_%d_k.json" % L))
        if c != 0:
            errs.append("%s rc %d" % (stem, c))
            continue
        j = jload(q, stem + ".json")
        m, p, s = j["memory"], j["plain"], j["spec"]
        mg = margin(j)
        row = {"ids": nids(j), "capacity": j["capacity"], "margin_mib": mg, "prefill_ms": p["prefill_ms"],
               "plain_ms_per_token": p["decode_ms"] / p["steps"], "spec_ms_per_token": s["decode_ms"] / (len(s["tokens"]) - 1),
               "rounds": len(s["rounds"]), "tokens_per_round": tpr(j)}
        info[L] = row
        if nids(j) != L or j["capacity"] != L + 2048:
            errs.append("%s: ids %r, capacity %r" % (stem, nids(j), j["capacity"]))
        if m["ledger_match"] is not True or m["kv"] != "fp8" or m["dense"] != "q8" or j.get("draft_dense") != "q8":
            errs.append("%s: ledger %r, kv %r, dense %r, draft %r" % (stem, m["ledger_match"], m["kv"], m["dense"], j.get("draft_dense")))
        if not arena(j.get("weight_arena")) or not arena(j.get("draft_arena")):
            errs.append("%s: weight_arena %r, draft_arena %r" % (stem, j.get("weight_arena"), j.get("draft_arena")))
        if len(ref["plain"]["tokens"]) != 256 or p["tokens"] != ref["plain"]["tokens"]:
            errs.append("%s: plain tokens differ from M2a's L_%d_k" % (stem, L))
        if s["equal_to_plain"] is not True or s["tokens"] != p["tokens"]:
            errs.append("%s: spec differs from plain" % stem)
        if mg < MARGIN_MIB:
            errs.append("%s: margin %.1f MiB < %d" % (stem, mg, MARGIN_MIB))
    return errs, info


def g3(q):
    runs = short_runs(q)
    errs, info, tot = [], {}, {"ka": [0, 0], "kad": [0, 0]}
    for p in PROMPTS:
        r = {a: runs[(p, a)] for a in ("ka", "kad")}
        if not all(isinstance(v, dict) for v in r.values()):
            errs.append("S %s: a run failed" % p)
            continue
        for a, v in r.items():
            tot[a][0] += v["spec"]["produced"]
            tot[a][1] += len(v["spec"]["rounds"])
        ratio = tpr(r["kad"]) / tpr(r["ka"])
        info[p] = {"ka": tpr(r["ka"]), "kad": tpr(r["kad"]), "ratio": ratio}
        if ratio < PROMPT_MIN:
            errs.append("S %s: kad / ka tokens per round %.4f < %.2f" % (p, ratio, PROMPT_MIN))
    if not errs:
        pooled = (tot["kad"][0] / tot["kad"][1]) / (tot["ka"][0] / tot["ka"][1])
        info["pooled_ratio"] = pooled
        if pooled < POOLED_MIN:
            errs.append("pooled kad / ka tokens per round %.4f < %.2f" % (pooled, POOLED_MIN))
    return errs, info


def smi_peak(q):
    peak = None
    with open(os.path.join(q, "X.smi.csv")) as f:
        for line in f:
            parts = line.strip().split(",")
            if len(parts) == 2 and parts[1].strip().isdigit():
                v = int(parts[1])
                peak = v if peak is None else max(peak, v)
    if peak is None:
        raise Incomplete("X.smi.csv has no samples")
    return peak


def g4(q):
    c = rc(q, "X")
    if c != 0:
        return ["X: server did not come up (rc %d)" % c], None
    p = os.path.join(q, "X.jsonl")
    if not os.path.exists(p):
        raise Incomplete("X.jsonl missing")
    with open(p) as f:
        rows = [json.loads(l) for l in f if l.strip()]
    want = {}
    for L in X_TIERS:
        for m in ("tok", "txt"):
            want["%s%d.plain" % (m, L)] = 1
            want["%s%d.spec" % (m, L)] = X_SPEC_ROUNDS
    got = {}
    for r in rows:
        got[r["tag"]] = got.get(r["tag"], 0) + 1
    if got != want:
        raise Incomplete("X requests %r (want %r)" % (got, want))
    errs, info, shas = [], {}, {}
    for r in rows:
        tag = "%s r%d" % (r["tag"], r["round"])
        if r.get("status") != 200:
            errs.append("X %s: status %r %s" % (tag, r.get("status"), r.get("error", "")))
            continue
        if r.get("finish") != "length" or r.get("completion_tokens") != X_TOKENS or r.get("prompt_tokens") != r.get("prompt_ids"):
            errs.append("X %s: finish %r, completion %r, prompt %r / %r" % (tag, r.get("finish"), r.get("completion_tokens"), r.get("prompt_tokens"), r.get("prompt_ids")))
        if not r.get("text_sha256"):
            errs.append("X %s: no text_sha256" % tag)
        shas.setdefault(r["tag"].split(".")[0], set()).add(r.get("text_sha256"))
        info.setdefault(r["tag"], []).append({"ttft_s": r.get("ttft_s"), "decode_ms_per_token": r.get("decode_ms_per_token"), "e2e_s": r.get("e2e_s")})
    for prompt, s in sorted(shas.items()):
        if len(s) != 1:
            errs.append("X %s: %d different outputs over plain and spec" % (prompt, len(s)))
    total = jload(q, "L_204800_kad.json")["memory"]["total"] / 2 ** 20
    peak = smi_peak(q)
    info["smi_peak_mib"], info["margin_mib"] = peak, total - peak
    if total - peak < MARGIN_MIB:
        errs.append("X: margin %.1f MiB (total %.1f - peak %d) < %d" % (total - peak, total, peak, MARGIN_MIB))
    return errs, info


def check(q):
    res, verdict = {"thresholds": {"selftest_min": SELFTEST_MIN, "margin_mib": MARGIN_MIB, "pooled_min": POOLED_MIN,
                                   "prompt_min": PROMPT_MIN}, "gates": {}}, "PASS"

    def gate(name, fn):
        nonlocal verdict
        try:
            errs, info = fn()
        except Incomplete as e:
            res["gates"][name] = {"status": "INCOMPLETE", "why": str(e)}
            if verdict == "PASS":
                verdict = "INCOMPLETE"
            return
        except (OSError, ValueError, KeyError, TypeError, IndexError, ZeroDivisionError) as e:
            res["gates"][name] = {"status": "INCOMPLETE", "why": "%s: %s" % (type(e).__name__, e)}
            if verdict == "PASS":
                verdict = "INCOMPLETE"
            return
        res["gates"][name] = {"status": "FAIL" if errs else "PASS", "errors": errs, "info": info}
        if errs:
            verdict = "FAIL"

    gate("G0", lambda: g0(q))
    gate("G1", lambda: g1(q))
    gate("G2", lambda: g2(q))
    gate("G3", lambda: g3(q))
    gate("G4", lambda: g4(q))
    res["result"] = verdict
    return res


def main(argv):
    if len(argv) != 1:
        raise SystemExit(__doc__)
    res = check(argv[0])
    print(json.dumps(res, indent=1, default=str))
    print("RESULT " + res["result"])
    return 0 if res["result"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

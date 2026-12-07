#!/usr/bin/env python3
"""Q4-17 M2a checker for queue 2026-12-07e (v3.0.236; contract: docs/07_tasks.md, Q4-17 card, "M2a 合同").

Usage: q4_17_m2a_check.py <queue dir>     prints the result json; last line "RESULT PASS|FAIL|INCOMPLETE"

  G0  selftest: rc 0 and "n / n cases passed" with n >= SELFTEST_MIN
  G1  C0 of the default path: a1 a2 a3 l, arm b on F equals D (plain and spec tokens), spec equal to plain on both
  G2  dense Q8_0 (q vs b): E1 283 items, every group's NLL ratio within 1 +- GROUP_TOL, pooled bootstrap 95% upper
      <= POOLED_UP; T17 bins 8,192 / 16,384 / 32,768: mean token NLL q - b <= BIN_DELTA per bin, <= BIN_MEAN over bins
  G3  FP8 K / V (k vs q): E1 as G2; T17 bins 8,192 ... 126,976 as G2; QSA kept recall at 131,072: the first QSA
      layer (3) identical at every position, every layer's mean recall >= RECALL_MIN
  G4  capacity and zero truncation (arm k, plain): 32,768 / 65,536 / 131,072 / 204,800 ids all committed (report ids),
      rc 0, ledger match, q8 + fp8, 256 tokens out with >= MIN_DISTINCT distinct ids; at 204,800 total - used(end)
      >= MARGIN_MIB
  G5  needle (serve-qwen4): every case fitted, keys unique; k single found 15 / 15 up to 131,072 and >= NEEDLE_200K_MIN
      of 5 at 204,800; up to 131,072 k finds at least as many cases as q, per mode (single, vt)
A run that did not start (no .rc file, or rc 98: GPU busy) or a missing input makes the result INCOMPLETE; a run that
failed (rc != 0) or a gate that is missed makes it FAIL. Report only: speeds, peaks, the 200,704 bin, margins.
"""
import json
import math
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import q4_nll_compare as nc  # noqa: E402

SELFTEST_MIN = 220
GROUP_TOL = 0.01
POOLED_UP = 1.005
BIN_DELTA = 0.02
BIN_MEAN = 0.01
RECALL_MIN = 0.75
MARGIN_MIB = 512
MIN_DISTINCT = 8
NEEDLE_200K_MIN = 4
E1_ITEMS = 283
PROMPTS = ("a1", "a2", "a3", "l")
TIERS = (32768, 65536, 131072, 204800)
BINS_B = (8192, 16384, 32768)
BINS_K = (8192, 16384, 32768, 65536, 126976)
QSA = ("3", "7", "11", "15", "19", "23", "27", "31", "35", "39")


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


def jlines(q, name):
    p = os.path.join(q, name)
    if not os.path.exists(p):
        raise Incomplete("%s missing" % name)
    with open(p) as f:
        return [json.loads(l) for l in f if l.strip()]


def g0(q):
    errs = []
    if rc(q, "K_selftest") != 0:
        errs.append("selftest rc != 0")
    m = re.findall(r"(\d+) / (\d+) cases passed", text(os.path.join(q, "K_selftest.log")))
    if not m or m[-1][0] != m[-1][1] or int(m[-1][1]) < SELFTEST_MIN:
        errs.append("selftest: %r (want n / n, n >= %d)" % (m[-1] if m else None, SELFTEST_MIN))
    return errs, {"cases": m[-1] if m else None}


def g1(q):
    errs, info = [], {}
    for p in PROMPTS:
        r = {}
        for side in ("F", "D"):
            if rc(q, "C_%s_%s" % (p, side)) != 0:
                errs.append("C %s %s rc != 0" % (p, side))
                continue
            r[side] = jload(q, "C_%s_%s.json" % (p, side))
        if len(r) < 2:
            continue
        f, d = r["F"], r["D"]
        same = f["plain"]["tokens"] == d["plain"]["tokens"] and f["spec"]["tokens"] == d["spec"]["tokens"]
        eq = f["spec"]["equal_to_plain"] is True and d["spec"]["equal_to_plain"] is True
        if not same:
            errs.append("C %s: F and D differ" % p)
        if not eq:
            errs.append("C %s: spec differs from plain" % p)
        info[p] = {"same": same, "spec_equal_plain": eq, "rounds_F": len(f["spec"]["rounds"]), "rounds_D": len(d["spec"]["rounds"])}
    return errs, info


def e1(q, ref, test):
    for a in (ref, test):
        if rc(q, "E_" + a) != 0:
            return ["E %s rc != 0" % a], None
    r, t = ({x["item"]: x for x in jlines(q, "E_%s.jsonl" % a)} for a in (ref, test))
    if len(r) != E1_ITEMS or set(r) != set(t):
        return ["E1 %s / %s: %d / %d items (want %d, the same)" % (ref, test, len(r), len(t), E1_ITEMS)], None
    errs, info = nc.compare(r, t)
    if errs:
        return ["E1 %s" % e for e in errs[:5]], None
    out = []
    for g, v in info["groups"].items():
        if abs(v["ratio"] - 1) > GROUP_TOL:
            out.append("E1 %s vs %s: group %s ratio %.5f" % (test, ref, g, v["ratio"]))
    if info["pooled_ci95"][1] > POOLED_UP:
        out.append("E1 %s vs %s: pooled upper %.5f > %.4f" % (test, ref, info["pooled_ci95"][1], POOLED_UP))
    return out, {k: info[k] for k in ("groups", "pooled_ratio", "pooled_ci95", "mean_abs_token_delta", "items", "tokens")}


def bins(q, ref, test, want):
    for a in (ref, test):
        if rc(q, "N_" + a) != 0:
            return ["N %s rc != 0" % a], None
    r, t = ({x["item"]: x for x in jlines(q, "N_%s.jsonl" % a)} for a in (ref, test))
    errs, deltas = [], {}
    for b in want:
        it = "lb/t17/%d" % b
        if it not in r or it not in t:
            raise Incomplete("bin %d missing (%s / %s)" % (b, ref, test))
        e, _ = nc.compare({it: r[it]}, {it: t[it]}, boot=10)
        if e:
            errs += ["bin %d: %s" % (b, x) for x in e]
            continue
        a, c = r[it]["token_nll"], t[it]["token_nll"]
        d = math.fsum(c) / len(c) - math.fsum(a) / len(a)
        deltas[b] = {"ref": math.fsum(a) / len(a), "test": math.fsum(c) / len(c), "delta": d}
        if d > BIN_DELTA:
            errs.append("bin %d: %s - %s = %+.4f nats / token > %.3f" % (b, test, ref, d, BIN_DELTA))
    if len(deltas) == len(want):
        mean = math.fsum(v["delta"] for v in deltas.values()) / len(deltas)
        if mean > BIN_MEAN:
            errs.append("bins: mean delta %+.4f > %.3f" % (mean, BIN_MEAN))
    return errs, deltas


def recall(q):
    if rc(q, "R_q") != 0 or rc(q, "R_k") != 0:
        return ["R rc != 0"], None
    if text(os.path.join(q, "recall.rc")).strip() != "0":
        return ["recall tool rc != 0"], None
    d = jload(q, "recall_k_vs_q.json")
    errs = []
    if sorted(d["layers"], key=int) != list(QSA):
        errs.append("recall layers %s" % sorted(d["layers"]))
    for l, v in d["layers"].items():
        if v["positions"] != 131072 - 2048:
            errs.append("recall L%s: %d positions" % (l, v["positions"]))
        if v["mean"] is None or v["mean"] < RECALL_MIN:
            errs.append("recall L%s: mean %r < %.2f" % (l, v["mean"], RECALL_MIN))
    l3 = d["layers"].get("3", {})
    if l3.get("mean") != 1.0 or l3.get("identical_share") != 1.0:
        errs.append("recall L3: %r / %r (FP8 K / V cannot change the first QSA layer's selection)" % (l3.get("mean"), l3.get("identical_share")))
    return errs, {l: {"mean": v["mean"], "p01": v["p01"], "identical_share": v["identical_share"]} for l, v in d["layers"].items()}


def g4(q):
    errs, info = [], {}
    for L in TIERS:
        stem = "L_%d_k" % L
        if rc(q, stem) != 0:
            errs.append("%s rc != 0" % stem)
            continue
        j = jload(q, stem + ".json")
        m, p = j["memory"], j["plain"]
        used = {u["mark"]: u["used"] for u in m["used"]}
        margin = (m["total"] - used.get("end", m["total"])) / 2 ** 20
        toks = p["tokens"]
        row = {"ids": j["ids"], "capacity": j["capacity"], "prefill_ms": p["prefill_ms"], "decode_ms_per_token": p["decode_ms"] / p["steps"],
               "margin_mib": margin, "ledger_match": m["ledger_match"], "kv": m["kv"], "dense": m["dense"], "distinct": len(set(toks))}
        info[L] = row
        if j["ids"] != L or j["capacity"] != L + 2048:
            errs.append("%s: ids %r, capacity %r" % (stem, j["ids"], j["capacity"]))
        if m["ledger_match"] is not True or m["kv"] != "fp8" or m["dense"] != "q8":
            errs.append("%s: ledger %r, kv %r, dense %r" % (stem, m["ledger_match"], m["kv"], m["dense"]))
        if len(toks) != 256 or len(set(toks)) < MIN_DISTINCT:
            errs.append("%s: %d tokens out, %d distinct" % (stem, len(toks), len(set(toks))))
        if L == 204800 and margin < MARGIN_MIB:
            errs.append("%s: margin %.1f MiB < %d" % (stem, margin, MARGIN_MIB))
    return errs, info


def g5(q):
    k, qq = jlines(q, "H_k.jsonl"), jlines(q, "H_q.jsonl")
    if len(k) != 28 or len(qq) != 21:
        raise Incomplete("needle cases: k %d (want 28), q %d (want 21)" % (len(k), len(qq)))
    errs = []
    for name, rows in (("k", k), ("q", qq)):
        if not all(r["fit_ok"] for r in rows):
            raise Incomplete("needle %s: %d cases not fitted" % (name, sum(not r["fit_ok"] for r in rows)))
        if len({r["key"] for r in rows}) != len(rows):
            errs.append("needle %s: keys not unique" % name)
    cnt = lambda rows, mode, pred: sum(1 for r in rows if r["mode"] == mode and pred(r["tokens_target"]) and r["found"])
    small = lambda t: t <= 131072
    info = {"k_single_le128k": cnt(k, "single", small), "k_single_200k": cnt(k, "single", lambda t: t == 204800),
            "k_vt_le128k": cnt(k, "vt", small), "k_vt_200k": cnt(k, "vt", lambda t: t == 204800),
            "q_single_le128k": cnt(qq, "single", small), "q_vt_le128k": cnt(qq, "vt", small)}
    if info["k_single_le128k"] != 15:
        errs.append("needle k single up to 131,072: %d / 15" % info["k_single_le128k"])
    if info["k_single_200k"] < NEEDLE_200K_MIN:
        errs.append("needle k single at 204,800: %d / 5 (< %d)" % (info["k_single_200k"], NEEDLE_200K_MIN))
    for mode in ("single", "vt"):
        if info["k_%s_le128k" % mode] < info["q_%s_le128k" % mode]:
            errs.append("needle %s up to 131,072: k %d < q %d" % (mode, info["k_%s_le128k" % mode], info["q_%s_le128k" % mode]))
    return errs, info


def report(q):
    out = {}
    try:
        n200 = jlines(q, "N200_k.jsonl")[0]["token_nll"]
        out["k_bin_200704_mean_nll"] = math.fsum(n200) / len(n200)
    except (Incomplete, IndexError, KeyError, ValueError) as e:
        out["k_bin_200704_mean_nll"] = "missing: %s" % e
    return out


def check(q):
    res, verdict = {"thresholds": {"selftest_min": SELFTEST_MIN, "group_tol": GROUP_TOL, "pooled_up": POOLED_UP, "bin_delta": BIN_DELTA,
                                   "bin_mean": BIN_MEAN, "recall_min": RECALL_MIN, "margin_mib": MARGIN_MIB, "min_distinct": MIN_DISTINCT,
                                   "needle_200k_min": NEEDLE_200K_MIN}, "gates": {}}, "PASS"

    def gate(name, fn):
        nonlocal verdict
        try:
            errs, info = fn()
        except Incomplete as e:
            res["gates"][name] = {"status": "INCOMPLETE", "why": str(e)}
            if verdict == "PASS":
                verdict = "INCOMPLETE"
            return
        except (OSError, ValueError, KeyError, TypeError, IndexError) as e:
            res["gates"][name] = {"status": "INCOMPLETE", "why": "%s: %s" % (type(e).__name__, e)}
            if verdict == "PASS":
                verdict = "INCOMPLETE"
            return
        res["gates"][name] = {"status": "FAIL" if errs else "PASS", "errors": errs, "info": info}
        if errs:
            verdict = "FAIL"

    def both(*parts):
        errs, info = [], {}
        for key, fn in parts:
            e, i = fn()
            errs += e
            info[key] = i
        return errs, info

    gate("G0", lambda: g0(q))
    gate("G1", lambda: g1(q))
    gate("G2", lambda: both(("e1", lambda: e1(q, "b", "q")), ("bins", lambda: bins(q, "b", "q", BINS_B))))
    gate("G3", lambda: both(("e1", lambda: e1(q, "q", "k")), ("bins", lambda: bins(q, "q", "k", BINS_K)), ("recall", lambda: recall(q))))
    gate("G4", lambda: g4(q))
    gate("G5", lambda: g5(q))
    res["report"] = report(q)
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

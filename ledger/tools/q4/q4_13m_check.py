#!/usr/bin/env python3
"""Q4-13M strict check: the native MTP draft (queue 2026-12-06n; contract docs/07_tasks.md, Q4 row, Q4-13M).

Reads the queue directory and writes one receipt (tmp, fsync, rename); the last line printed is the verdict.
  A     qwen4-mtp on Q4-08's p1..p3 x hidden norm (global, stream), depth 5, against qwen4-mtp-ref with the experts as
        the GPU loads them (nvfp4): recomputed here from the raw logits, every draft step's largest |GPU - CPU| over
        max(1, largest |CPU|) is at most REL and matches the reference's own figure; every draft is the argmax of the
        GPU's own logits and the next step's input; ids, depth, norm, sizes as the receipt says; no non-finite value;
        the ledger equal, with mtp_state. Reported only: the CPU argmax agreement, the BF16-expert reference.
  C     qwen4-spec mtp on Q4-13's a1 a2 a3 l, every (hidden norm, depth 1..5): plain tokens equal to Q4-13's, every
        run's tokens equal to plain and rebuilt from its rounds; at rounds 0, 7, 15 the incremental draft equal to a
        fresh session's (anchor, drafts, logits bit for bit); the ledger equal, with mtp_state.
  S     ROUNDS rounds per prompt of qwen4-spec mtp (global, depths 1..5, rotated left by the round) and of DFlash2,
        alternating which goes first: tokens as in C; every MTP run's rounds identical to C's for its (norm, depth);
        DFlash2's identical to Q4-13's; commit mode StateOnly (the default since v3.0.219) in C and S. Timing medians (decode ms per plain step) are reported with
        the pre-registered default rules: the MTP draft becomes the default if at its best fixed depth (the smallest
        geometric mean of MTP / DFlash2 over the prompts) that mean is at most ADOPT and no prompt is above 1; the
        stream-wise hidden norm becomes the default if at that depth its tokens per round are at least HNORM_SWITCH
        times the global norm's on at least 3 of the 4 prompts.
  runs  every expected STATUS line once, rc 0, and the queue's rcs 0.
"""
import argparse
import array
import json
import math
import os
import re
import statistics
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lq_pw04_check as pw4  # noqa: E402

PROMPTS_A = ("p1", "p2", "p3")
HNORMS = ("global", "stream")
PROMPTS = pw4.PROMPTS
DEPTHS = (1, 2, 3, 4, 5)
DEPTH_A = 5
CHECKS = (0, 7, 15)
ROUNDS = 3
N = pw4.N
# v3.0.220: about 5.5x the smoke's largest (5.4e-4, a1, both norms, step 5).
REL = 3e-3
ADOPT = 0.97
HNORM_SWITCH = 1.05
SHARED = [8, 2048]
STREAMS, HIDDEN, VOCAB = 4, 2048, 248320
RUN_RE = re.compile(r" (A p\d (?:global|stream)|C \w+|S \w+ (?:mtp|df2) r\d|X p\d (?:global|stream) (?:nvfp4|bf16)) rc=(\d+)")


def run_names():
    names = ["A %s %s" % (p, h) for p in PROMPTS_A for h in HNORMS]
    names += ["C %s" % p for p in PROMPTS]
    names += ["S %s %s r%d" % (p, a, k) for k in range(1, ROUNDS + 1) for p in PROMPTS for a in ("mtp", "df2")]
    names += ["X %s %s %s" % (p, h, e) for p in PROMPTS_A for h in HNORMS for e in ("nvfp4", "bf16")]
    return names


def floats(path, code):
    a = array.array(code)
    with open(path, "rb") as f:
        a.frombytes(f.read())
    if sys.byteorder != "little":
        a.byteswap()
    return a


def ids_of(path):
    return [int(x) for x in re.findall(r"\d+", pw4.text(path))]


def argmax(v):
    best, bi = -math.inf, 0
    for i, x in enumerate(v):
        if x > best:
            best, bi = x, i
    return bi


def ledger_ok(j):
    m = j.get("memory") or {}
    items = {r.get("name"): r for r in m.get("ledger") or []}
    x = items.get("mtp_state") or {}
    return m.get("ledger_match") is True and isinstance(x.get("planned"), int) and x.get("planned", 0) > 0 and x.get("planned") == x.get("allocated")


def check_a(q):
    errs, rep, shas = [], {}, {}
    for p in PROMPTS_A:
        ids = ids_of(os.path.join(q, p + ".ids"))
        for hn in HNORMS:
            name = "A_%s_%s" % (p, hn)
            base = os.path.join(q, name)
            try:
                j = pw4.jload(base + ".json")
                ref = pw4.jload(base + ".ref_nvfp4.json")
                bref = pw4.jload(base + ".ref_bf16.json")
            except (OSError, ValueError) as e:
                errs.append("%s: %s" % (name, e))
                continue
            e0 = len(errs)
            drafts, anchor = j.get("drafts") or [], j.get("anchor")
            if not ids or j.get("ids") != ids:
                errs.append("%s: ids differ from %s.ids" % (name, p))
            if (j.get("depth"), j.get("hnorm"), j.get("experts"), len(drafts)) != (DEPTH_A, hn, "nvfp4", DEPTH_A):
                errs.append("%s: depth %r, hnorm %r, experts %r, %d drafts" % (name, j.get("depth"), j.get("hnorm"), j.get("experts"), len(drafts)))
            if (j.get("streams"), j.get("hidden"), j.get("vocab")) != (STREAMS, HIDDEN, VOCAB):
                errs.append("%s: streams / hidden / vocab %r" % (name, (j.get("streams"), j.get("hidden"), j.get("vocab"))))
            if j.get("nonfinite") != 0:
                errs.append("%s: %r non-finite values" % (name, j.get("nonfinite")))
            if not ledger_ok(j):
                errs.append("%s: ledger not equal or without mtp_state" % name)
            files = {"h.f32": len(ids) * STREAMS * HIDDEN * 4, "mtp.f32": DEPTH_A * VOCAB * 4, "ref_nvfp4.f64": DEPTH_A * VOCAB * 8, "ref_bf16.f64": DEPTH_A * VOCAB * 8}
            for f, size in files.items():
                path = base + "." + f
                if not os.path.isfile(path) or os.path.getsize(path) != size:
                    errs.append("%s.%s: %s bytes, want %d" % (name, f, os.path.getsize(path) if os.path.isfile(path) else "no", size))
            if len(errs) > e0:
                continue
            shas.update({name + "." + f: pw4.sha(base + "." + f) for f in files})
            g = floats(base + ".mtp.f32", "f")
            h = floats(base + ".h.f32", "f")
            if any(not math.isfinite(x) for x in h):
                errs.append("%s: non-finite trunk streams" % name)
            steps = []
            for ex, r in (("nvfp4", ref), ("bf16", bref)):
                if (r.get("experts"), r.get("hnorm"), r.get("tokens"), len(r.get("steps") or [])) != (ex, hn, len(ids), DEPTH_A):
                    errs.append("%s.ref_%s: experts %r, hnorm %r, tokens %r, %d steps" % (name, ex, r.get("experts"), r.get("hnorm"), r.get("tokens"), len(r.get("steps") or [])))
            if len(errs) > e0:
                continue
            c = floats(base + ".ref_nvfp4.f64", "d")
            cb = floats(base + ".ref_bf16.f64", "d")
            for s in range(DEPTH_A):
                gs, cs, bs = g[s * VOCAB:(s + 1) * VOCAB], c[s * VOCAB:(s + 1) * VOCAB], cb[s * VOCAB:(s + 1) * VOCAB]
                if any(not math.isfinite(x) for x in gs) or any(not math.isfinite(x) for x in cs):
                    errs.append("%s step %d: non-finite logits" % (name, s + 1))
                    continue
                diff = max(abs(a - b) for a, b in zip(gs, cs))
                rel = diff / max(1.0, max(abs(x) for x in cs))
                ga, ca, ba = argmax(gs), argmax(cs), argmax(bs)
                rs = ref["steps"][s]
                want_in = anchor if s == 0 else drafts[s - 1]
                if drafts[s] != ga:
                    errs.append("%s step %d: draft %r is not the GPU logits' argmax %d" % (name, s + 1, drafts[s], ga))
                if rs.get("gpu_draft") != drafts[s] or rs.get("input_token") != want_in or bref["steps"][s].get("input_token") != want_in:
                    errs.append("%s step %d: the reference ran %r -> %r, the GPU %r -> %r" % (name, s + 1, rs.get("input_token"), rs.get("gpu_draft"), want_in, drafts[s]))
                if not isinstance(rs.get("relative"), (int, float)) or abs(rs["relative"] - rel) > 1e-6 * max(rel, 1e-6):
                    errs.append("%s step %d: reference relative %r, recomputed %.6g" % (name, s + 1, rs.get("relative"), rel))
                if rel > REL:
                    errs.append("%s step %d: GPU logits off the CPU's by %.3g (relative), above %g" % (name, s + 1, rel, REL))
                bdiff = max(abs(a - b) for a, b in zip(gs, bs))
                steps.append({"relative": rel, "max_abs_diff": diff, "equal": ga == ca, "cpu_gap": cs[ca] - cs[ga],
                              "bf16_equal": ga == ba, "bf16_relative": bdiff / max(1.0, max(abs(x) for x in bs))})
            rep[name] = {"anchor": anchor, "drafts": drafts, "steps": steps}
    return errs, rep, shas


def rebuilt(run, n_ids, d):
    rs = run.get("rounds") or []
    if not rs:
        return None
    pos, seq = n_ids, [rs[0].get("anchor")]
    for i, r in enumerate(rs):
        dr, acc = r.get("drafts") or [], r.get("accepted")
        if r.get("pos") != pos or len(dr) != d or not isinstance(acc, int) or not 0 <= acc <= d:
            return None
        if i > 0 and r.get("anchor") != rs[i - 1].get("bonus"):
            return None
        seq += dr[:acc] + [r.get("bonus")]
        pos += acc + 1
    if len(seq) != run.get("produced") or len(seq) < N:
        return None
    return seq[:N]


def tpr(run):
    rs = run.get("rounds") or []
    return sum(r["accepted"] + 1 for r in rs) / len(rs) if rs else None


def check_c(q, q13):
    errs, rep, rounds = [], {}, {}
    for p in PROMPTS:
        name = "C_%s" % p
        try:
            j = pw4.jload(os.path.join(q, name + ".json"))
            want = pw4.jload(os.path.join(q13, "S_%s.json" % p))["plain"]["tokens"]
        except (OSError, ValueError, KeyError, TypeError) as e:
            errs.append("%s: %s" % (name, e))
            continue
        m = j.get("mtp") or {}
        n_ids = len(j.get("ids") or [])
        if (j.get("plain") or {}).get("tokens") != want or len(want) != N:
            errs.append("%s: plain tokens differ from Q4-13's" % name)
        if j.get("gemv_shared") != SHARED or (m.get("depths"), m.get("hnorms"), m.get("rotate"), m.get("fresh_check")) != (list(DEPTHS), list(HNORMS), 0, list(CHECKS)):
            errs.append("%s: gemv_shared %r, mtp %r" % (name, j.get("gemv_shared"), m))
        if not ledger_ok(j):
            errs.append("%s: ledger not equal or without mtp_state" % name)
        if j.get("commit_mode") != "StateOnly":
            errs.append("%s: commit mode %r, want StateOnly" % (name, j.get("commit_mode")))
        runs = j.get("spec_runs") or []
        cfg = [(r.get("hnorm"), r.get("depth")) for r in runs]
        if cfg != [(h, d) for h in HNORMS for d in DEPTHS]:
            errs.append("%s: configurations %r" % (name, cfg))
            continue
        rep[p] = {}
        for r in runs:
            key, tag = (r["hnorm"], r["depth"]), "%s %s depth %d" % (name, r["hnorm"], r["depth"])
            if r.get("equal_to_plain") is not True or r.get("tokens") != want:
                errs.append("%s: tokens differ from plain" % tag)
            if rebuilt(r, n_ids, r["depth"]) != want:
                errs.append("%s: rounds do not rebuild the tokens" % tag)
            rs = r.get("rounds") or []
            fc = r.get("fresh_check") or []
            at = [i for i in CHECKS if i < len(rs)]
            if [x.get("round") for x in fc] != at:
                errs.append("%s: fresh checks at %r, want %r" % (tag, [x.get("round") for x in fc], at))
            for x in fc:
                i = x.get("round")
                rd = rs[i] if isinstance(i, int) and 0 <= i < len(rs) else {}
                if x.get("equal") is not True or x.get("logits_bitwise") is not True or x.get("max_abs_diff") != 0:
                    errs.append("%s round %r: the fresh session's draft differs (equal %r, bitwise %r, max diff %r)" % (tag, i, x.get("equal"), x.get("logits_bitwise"), x.get("max_abs_diff")))
                if (x.get("pos"), x.get("anchor"), x.get("drafts")) != (rd.get("pos"), rd.get("anchor"), rd.get("drafts")) or x.get("fresh_drafts") != rd.get("drafts"):
                    errs.append("%s round %r: the fresh check is not that round's" % (tag, i))
            rounds[(p,) + key] = pw4.rounds_of(r)
            rep[p]["%s/%d" % key] = {"rounds": len(rs), "tokens_per_round": tpr(r), "accepted_mean": statistics.mean(x["accepted"] for x in rs) if rs else None}
    return errs, rep, rounds


def check_s(q, q13, c_rounds):
    errs, ms, modes = [], {p: {"plain": [], "df2": [], "mtp": {d: [] for d in DEPTHS}, "draft": {d: [] for d in DEPTHS}} for p in PROMPTS}, set()
    for p in PROMPTS:
        try:
            ref = pw4.jload(os.path.join(q13, "S_%s.json" % p))
            want, want_rounds = ref["plain"]["tokens"], pw4.rounds_of(ref["spec"])
        except (OSError, ValueError, KeyError, TypeError) as e:
            errs.append("Q4-13 S_%s: %s" % (p, e))
            continue
        for k in range(1, ROUNDS + 1):
            for a in ("mtp", "df2"):
                name = "S_%s_%s_r%d" % (p, a, k)
                try:
                    j = pw4.jload(os.path.join(q, name + ".json"))
                except (OSError, ValueError) as e:
                    errs.append("%s: %s" % (name, e))
                    continue
                pl = j.get("plain") or {}
                modes.add(j.get("commit_mode"))
                if pl.get("tokens") != want or pl.get("steps") != N - 1 or j.get("gemv_shared") != SHARED:
                    errs.append("%s: plain tokens / steps / gemv_shared off" % name)
                    continue
                if not (j.get("memory") or {}).get("ledger_match"):
                    errs.append("%s: ledger not equal" % name)
                ms[p]["plain"].append(pl["decode_ms"] / (N - 1))
                if a == "df2":
                    sp = j.get("spec") or {}
                    if sp.get("tokens") != want or pw4.rounds_of(sp) != want_rounds:
                        errs.append("%s: tokens or rounds differ from Q4-13's" % name)
                        continue
                    ms[p]["df2"].append(sp["decode_ms"] / (N - 1))
                    continue
                m = j.get("mtp") or {}
                if (m.get("depths"), m.get("hnorms"), m.get("rotate"), m.get("fresh_check")) != (list(DEPTHS), ["global"], k, []):
                    errs.append("%s: mtp %r" % (name, m))
                    continue
                order = [("global", d) for d in DEPTHS]
                order = order[k % len(order):] + order[:k % len(order)]
                runs = j.get("spec_runs") or []
                if [(r.get("hnorm"), r.get("depth")) for r in runs] != order:
                    errs.append("%s: configurations %r, want %r" % (name, [(r.get("hnorm"), r.get("depth")) for r in runs], order))
                    continue
                for r in runs:
                    d = r["depth"]
                    if r.get("equal_to_plain") is not True or r.get("tokens") != want or pw4.rounds_of(r) != c_rounds.get((p, "global", d)):
                        errs.append("%s depth %d: tokens or rounds differ from C's" % (name, d))
                        continue
                    ms[p]["mtp"][d].append(r["decode_ms"] / (N - 1))
                    dm = [x.get("draft_ms") for x in r.get("rounds") or [] if isinstance(x.get("draft_ms"), (int, float))]
                    if dm:
                        ms[p]["draft"][d].append(statistics.median(dm))
    if modes != {"StateOnly"}:
        errs.append("commit modes %r (StateOnly, the default, wanted)" % sorted(map(str, modes)))
    return errs, ms, sorted(map(str, modes))


def decide(ms, c_rep):
    med = {p: {"plain": pw4.med(ms[p]["plain"]), "df2": pw4.med(ms[p]["df2"]), "mtp": {d: pw4.med(ms[p]["mtp"][d]) for d in DEPTHS},
               "draft_ms": {d: pw4.med(ms[p]["draft"][d]) for d in DEPTHS}} for p in PROMPTS}
    geo = {}
    for d in DEPTHS:
        r = [med[p]["mtp"][d] / med[p]["df2"] for p in PROMPTS if med[p]["mtp"][d] and med[p]["df2"]]
        geo[d] = math.exp(statistics.mean(math.log(x) for x in r)) if len(r) == len(PROMPTS) else None
    known = [d for d in DEPTHS if geo[d] is not None]
    best = min(known, key=lambda d: geo[d]) if known else None
    adopt = best is not None and geo[best] <= ADOPT and all(med[p]["mtp"][best] / med[p]["df2"] <= 1.0 for p in PROMPTS)
    wins = 0
    if best is not None:
        for p in PROMPTS:
            g, s = (c_rep.get(p) or {}).get("global/%d" % best), (c_rep.get(p) or {}).get("stream/%d" % best)
            if g and s and g["tokens_per_round"] and s["tokens_per_round"] and s["tokens_per_round"] >= HNORM_SWITCH * g["tokens_per_round"]:
                wins += 1
    return {"ms_per_token": med, "geomean_mtp_over_df2": geo, "best_depth": best, "adopt_mtp_default": adopt,
            "stream_wins": wins, "hnorm_default": "stream" if wins >= 3 else "global"}


def check(q, q13, rcs):
    res = {"thresholds": {"rel": REL, "adopt": ADOPT, "hnorm_switch": HNORM_SWITCH, "depths": list(DEPTHS), "depth_a": DEPTH_A,
                          "fresh_check": list(CHECKS), "rounds": ROUNDS}}
    aerr, res["a"], shas = check_a(q)
    cerr, res["c"], c_rounds = check_c(q, q13)
    serr, ms, res["commit_modes"] = check_s(q, q13, c_rounds)
    res["decision"] = decide(ms, res["c"]) if not serr else None
    sts = pw4.text(os.path.join(q, "STATUS"))
    lines = RUN_RE.findall(sts)
    got = {}
    for n, rc in lines:
        got.setdefault(n, []).append(rc)
    want = run_names()
    rerr = ["run %s: %r" % (n, got.get(n)) for n in want if got.get(n) != ["0"]]
    rerr += ["unexpected run line %s" % n for n in got if n not in want]
    if str(rcs) != "0":
        rerr.append("queue rcs %r" % rcs)
    res["runs"] = {"want": len(want), "lines": len(lines), "ok": not rerr}
    res["sha256"] = shas
    errs = aerr + cerr + serr + rerr
    res["errors"] = errs
    res["verdict"] = "PASS" if not errs else "FAIL"
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("q")
    ap.add_argument("--q13", required=True)
    ap.add_argument("--rcs", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    res = check(a.q, a.q13, a.rcs)
    tmp = a.out + ".tmp"
    with open(tmp, "w") as f:
        json.dump(res, f, indent=1, sort_keys=True)
        f.flush()
        os.fsync(f.fileno())
    os.rename(tmp, a.out)
    for e in res["errors"][:40]:
        print(e)
    print(res["verdict"])
    return 0 if res["verdict"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())

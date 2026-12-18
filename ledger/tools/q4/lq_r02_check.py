#!/usr/bin/env python3
"""LQ-R02 fidelity and state of the fixed-T loop on the GPU session, P0 (contract: docs/07_tasks.md, LQ row, R02,
v3.0.211): strict check. It reuses the frozen per-run checks of lq_r01_check.py (S0-S5) and q4_12_check.py (the
transaction) with their thresholds unchanged.

One binary F (LoopFault, TxnFault::SkipExtraPassRestore). Inputs, all read from disk:
  Q      the queue dir; O, Q00, RD as for lq_r01_check (R00's T2 / T3 oracle, R00's CPU T1 NLLs, refd)
  R01    R01's recheck receipt (r01_recheck.json): the sha256 of every R01 GPU file;  R8: Q4-08's GPU files
Parts:
  P0 unchanged loop  S_<p>_{b,t1,t2,t3} on Q4-08 p1..p3 as R01 ran them: lq_r01_check's S0-S5 hold, and every file
                     (logits, layers, stepwise, teacher layers) has the sha256 R01's receipt gives, so the default
                     path is R01's bit for bit; L_t3_16 (T3, 16,384 ids, visits 3 / 44 / 47 / 71) the same against
                     R01's long receipt, so R01's long results (bypass, prelude, launch sizes 1 / 128 / 171, the fresh
                     QSA state in the sparse range) hold for this binary
  N  negative controls  N_<f>_<p>_t<T>, f in FAULTS, T 2 and 3, each prompt: the run in place of R01's arm tT (b and t1
                     from P0) through lq_r01_check's short-prompt check: its receipt names the fault, S0 and S1 hold,
                     and for each T at least one of S2, S3, S5 fails (the gates catch the defect). The one S0 fact
                     waived for a fault arm is 32 generated ids: qwen4-gpu stops at an EOS, and the check's view pads
                     the ids so that S2-S5 (none of which reads them) still run; the receipt records it
  X  transactions    x<T>/{s,l}, T 2 and 3: qwen4-txn --loop --passes T on Q4-12's s (Q4-08 p2) and l (6,144 ids)
                     with the arms txn, gdn, ple, replay and pass (TxnFault::SkipExtraPassRestore): q4_12_check's
                     per-prompt check with pass among its fault arms (txn bit for bit against the looped plain
                     reference, coverage, l on the sparse path, every fault arm caught); loop receipt (passes, visits
                     56 / 72, ledger), a plan fingerprint that is not the trunk's, one per T for s and l, different
                     between T; snapshot bytes one per T, above the trunk's (66,158,592, Q4-12), T3's above T2's
  R  regression      Q4-08 p1..p3 trunk files (qwen4-gpu --teacher --generate 32) with R8's sha256
  runs               rcs == "0" and one rc=0 line per run in STATUS
Report only: per fault, prompt and arm the S2 / S3 / S5 numbers; X times and snapshot bytes.
usage: lq_r02_check.py QUEUE_DIR --oracle O --r00q Q00 --ref RD --r01 R01_JSON --r8 R8 --rcs N [--out FILE];
prints the json, then PASS or FAIL.
"""
import json, os, re, shutil, sys, tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lq_r01_check as r01  # noqa: E402
import q4_12_check as q12  # noqa: E402

FAULTS = ("rem", "unfolded", "norm", "nomix", "shared")
CATCH = ("S2", "S3", "S5")
X_PASSES = (2, 3)
VISITS = {2: 56, 3: 72}
TRUNK_SNAPSHOT = 66158592
L_STEM = "t3_16"
L_FILE = re.compile(r"^L\d+\.(?:in|out|attn_in)\.f32$|^L\d+\.kept\.u32$")
X_ARMS = dict(q12.ARMS, **{"pass": "SkipExtraPassRestore"})


def jload(path):
    with open(path) as f:
        return json.load(f)


def summary(info):
    """The S2 / S3 / S5 numbers of a short-prompt check's arms."""
    out = {}
    for a, x in (info.get("arms") or {}).items():
        out[a] = {"s2_max": x["s2"]["delta_rel_max"], "s2_worst_visit": x["s2"]["worst_visit"], "s3_mean": x["s3"]["mean_abs_dnll"],
                  "s3_max": x["s3"]["max_abs_dnll"], "s3_top1_bad": len(x["s3"]["top1_mismatch_beyond_gap"]),
                  "s5_logits": x["s5"]["logits_rel"], "s5_nll": x["s5"]["nll_rel"], "s4": x["s4"]["pass"]}
    return out


def p0_part(q, o, q00, rd, r00, rec, cfg):
    res, ok = {}, True
    for p in r01.PROMPTS:
        errs, info = r01.short_prompt(q, o, q00, rd, p, r00, cfg)
        want = ((rec.get("prompts") or {}).get(p) or {}).get("sha256") or {}
        got = info.get("sha256") or {}
        for a in r01.S_ARMS:
            for e in r01.S_FILES:
                w = (want.get("S_" + a) or {}).get(e)
                if w is None or (got.get("S_" + a) or {}).get(e) != w:
                    errs.append("P0: S_%s_%s.%s is not R01's file" % (p, a, e))
        res[p] = {"errors": errs, "arms": summary(info), "sha256": got}
        ok &= not errs
    errs, want = [], ((rec.get("long") or {}).get("sha256") or {}).get(L_STEM) or {}
    pre = "L_%s." % L_STEM
    have = {f[len(pre):]: os.path.join(q, f) for f in os.listdir(q) if f.startswith(pre) and L_FILE.match(f[len(pre):])}
    if not want:
        errs.append("P0: R01's receipt has no sha256 for L_" + L_STEM)
    if sorted(have) != sorted(want):
        errs.append("P0: L_%s files %r, R01's %r" % (L_STEM, sorted(have), sorted(want)))
    got = {k: q12.sha(path) for k, path in sorted(have.items())}
    errs += ["P0: L_%s.%s is not R01's file" % (L_STEM, k) for k in sorted(want) if k in got and got[k] != want[k]]
    try:
        j = jload(os.path.join(q, "L_%s.json" % L_STEM))
        if j.get("nonfinite") != 0 or (j.get("memory") or {}).get("ledger_match") is not True or (j.get("loop") or {}).get("passes") != 3 or j.get("visits") != 72:
            errs.append("P0: L_%s receipt (nonfinite, ledger, passes, visits)" % L_STEM)
    except (OSError, ValueError) as e:
        errs.append("P0: L_%s receipt %r" % (L_STEM, e))
    res["long"] = {"errors": errs, "sha256": got}
    return ok and not errs, res


def n_part(q, o, q00, rd, r00, cfg):
    res, ok = {}, True
    for f in FAULTS:
        for p in r01.PROMPTS:
            errs, rep = [], {}
            view = tempfile.mkdtemp(prefix=".r02view_", dir=q)
            try:
                for a in ("b", "t1"):
                    for e in r01.S_FILES + ("json",):
                        name = "S_%s_%s.%s" % (p, a, e)
                        os.symlink(os.path.abspath(os.path.join(q, name)), os.path.join(view, name))
                eos = {}
                for t in (2, 3):
                    stem = "N_%s_%s_t%d" % (f, p, t)
                    for e in r01.S_FILES:
                        os.symlink(os.path.abspath(os.path.join(q, "%s.%s" % (stem, e))), os.path.join(view, "S_%s_t%d.%s" % (p, t, e)))
                    try:
                        j = jload(os.path.join(q, stem + ".json"))
                    except (OSError, ValueError) as x:
                        errs.append("%s: receipt %r" % (stem, x))
                        continue
                    if (j.get("loop") or {}).get("fault") != f:
                        errs.append("%s: the receipt names fault %r" % (stem, (j.get("loop") or {}).get("fault")))
                    ids = (j.get("generate") or {}).get("ids") or []
                    if 0 < len(ids) < 32:
                        eos["t%d" % t] = len(ids)
                        j["generate"]["ids"] = ids + [-1] * (32 - len(ids))
                    with open(os.path.join(view, "S_%s_t%d.json" % (p, t)), "w") as fo:
                        json.dump(j, fo)
                if not errs:
                    e2, info = r01.short_prompt(view, o, q00, rd, p, r00, cfg)
                    errs += [e for e in e2 if e.startswith(("S0", "S1"))]
                    caught = {"t%d" % t: [g for g in CATCH if "%s: t%d fails" % (g, t) in e2] for t in (2, 3)}
                    errs += ["%s %s t%d: no gate catches it" % (f, p, t) for t in (2, 3) if not errs and not caught["t%d" % t]]
                    rep = {"caught": caught, "eos_early": eos, "arms": summary(info),
                           "sha256": {a: v for a, v in (info.get("sha256") or {}).items() if a in ("S_t2", "S_t3")}}
            except OSError as x:
                errs.append("view: %r" % x)
            finally:
                shutil.rmtree(view, ignore_errors=True)
            res["%s_%s" % (f, p)] = {"errors": errs, **rep}
            ok &= not errs
    return ok, res


def x_part(q):
    res, ok, fps, snaps = {}, True, {}, {}
    saved = q12.ARMS
    q12.ARMS = X_ARMS
    try:
        for t in X_PASSES:
            d = os.path.join(q, "x%d" % t)
            for p in q12.PROMPTS:
                key = "x%d_%s" % (t, p)
                try:
                    with open(os.path.join(d, p + ".ids")) as f:
                        ids = [int(x) for x in f.read().split()]
                    j = jload(os.path.join(d, p + ".json"))
                except (OSError, ValueError) as e:
                    res[key] = {"errors": ["receipt: %r" % e]}
                    ok = False
                    continue
                errs, info = q12.check_prompt(d, p, ids)
                if (j.get("loop") or {}).get("passes") != t or j.get("visits") != VISITS[t]:
                    errs.append("loop receipt: passes %r, visits %r" % ((j.get("loop") or {}).get("passes"), j.get("visits")))
                if (j.get("memory") or {}).get("ledger_match") is not True:
                    errs.append("ledger_match is not true")
                fp = j.get("plan_fingerprint")
                if not fp or fp == r01.TRUNK_FP:
                    errs.append("plan fingerprint %r" % fp)
                fps.setdefault(t, set()).add(fp)
                snaps.setdefault(t, set()).add(j.get("snapshot_bytes"))
                res[key] = {"errors": errs, **info}
                ok &= not errs
    finally:
        q12.ARMS = saved
    errs = []
    for t in X_PASSES:
        if len(fps.get(t, ())) != 1 or len(snaps.get(t, ())) != 1:
            errs.append("T%d: s and l disagree on the fingerprint or snapshot bytes" % t)
    one = {t: next(iter(snaps.get(t) or {None})) for t in X_PASSES}
    if not all(isinstance(one[t], int) for t in X_PASSES) or not TRUNK_SNAPSHOT < one[2] < one[3]:
        errs.append("snapshot bytes %r: need %d < T2 < T3" % (one, TRUNK_SNAPSHOT))
    if fps.get(2) == fps.get(3):
        errs.append("T2 and T3 have the same plan fingerprint")
    res["receipts"] = {"errors": errs, "snapshot_bytes": one, "fingerprints": {t: sorted(map(str, fps.get(t, ()))) for t in X_PASSES}}
    return ok and not errs, res


def check(q, o, q00, rd, r01_json, r8, rcs, cfg=None):
    cfg = dict(r01.CFG, **(cfg or {}))
    res = {"faults": list(FAULTS), "x_arms": X_ARMS}
    ok = rcs == "0"
    try:
        r00 = jload(os.path.join(o, "r00.json"))
        rec = jload(r01_json)
    except (OSError, ValueError) as e:
        r00, rec = {}, {}
        res["input_error"] = repr(e)
    if r00.get("verdict") != "PASS" or rec.get("verdict") != "PASS":
        ok = False
        res["inputs"] = "r00.json or R01's receipt does not say PASS"
    for name, part in (("p0", lambda: p0_part(q, o, q00, rd, r00, rec, cfg)), ("n", lambda: n_part(q, o, q00, rd, r00, cfg)), ("x", lambda: x_part(q))):
        good, res[name] = part()
        ok &= good
    res["regression"] = {}
    for p in ("p1", "p2", "p3"):
        for e in q12.R_FILES:
            a, b = os.path.join(q, "r_%s.%s" % (p, e)), os.path.join(r8, "%s.%s" % (p, e))
            pair = [q12.sha(a) if os.path.exists(a) else None, q12.sha(b) if os.path.exists(b) else None]
            res["regression"]["%s.%s" % (p, e)] = pair
            ok &= pair[0] is not None and pair[0] == pair[1]
    try:
        with open(os.path.join(q, "STATUS")) as f:
            st = f.read()
    except OSError:
        st = ""
    lines = re.findall(r" (R p[123]|S p[123] (?:b|t1|t2|t3)|L t3_16|N [a-z]+ p[123] t[23]|X x[23] [sl]) rc=(\d+)", st)
    want = sorted(["R " + p for p in r01.PROMPTS] + ["S %s %s" % (p, a) for p in r01.PROMPTS for a in r01.S_ARMS] + ["L " + L_STEM]
                  + ["N %s %s t%d" % (f, p, t) for f in FAULTS for p in r01.PROMPTS for t in (2, 3)] + ["X x%d %s" % (t, p) for t in X_PASSES for p in ("s", "l")])
    runs_ok = sorted(x for x, _ in lines) == want and all(c == "0" for _, c in lines)
    res["runs"] = {"rcs": rcs, "lines": len(lines), "want": len(want), "nonzero": [x for x, c in lines if c != "0"], "ok": runs_ok}
    ok &= runs_ok
    res["verdict"] = "PASS" if ok else "FAIL"
    return res


def main():
    args = sys.argv[1:]
    opt = {}
    for k in ("--oracle", "--r00q", "--ref", "--r01", "--r8", "--rcs", "--out"):
        if k in args:
            i = args.index(k)
            opt[k] = args[i + 1]
            del args[i:i + 2]
    res = check(args[0], opt["--oracle"], opt["--r00q"], opt["--ref"], opt["--r01"], opt["--r8"], opt.get("--rcs", ""))
    text = json.dumps(res, indent=1, sort_keys=True, default=str)
    out = opt.get("--out")
    if out:  # the receipt is on disk (tmp, fsync, rename) before the verdict is printed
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

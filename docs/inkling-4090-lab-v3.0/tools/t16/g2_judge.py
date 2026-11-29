#!/usr/bin/env python3
"""T51: fail-closed verdict over a G2's raw outputs (t16_g2.sh). Every expected step, file and
number must be present and finite; anything missing, extra-failed, unparsable or older than --since
is a failure. T14 (speed) is not judged here; set D of T20 is a known FAIL and only has to be
complete. --selftest damages copies of the run and requires a failure for each.
usage: g2_judge.py RUNS_DIR [--since YYYYmmddTHHMMSSZ] [--selftest]   (exit 0 pass, 1 fail)"""
import argparse
import json
import math
from pathlib import Path
import re
import shutil
import sys
import tempfile

W2 = ["pip", "llama-ub1", "n0-builtin", "astral-dump", "n0", "astral-kld", "refseq", "v567", "guard-end"]
T19 = ["guard-start", "ids-c", "cseq", "manifest", "ll-single", "ll-batch", "as1", "as2", "verify-model", "generate", "guard-end"]
T20 = ["guard-start", "ids", "bseq", "manifest", "ll-single", "ll-batch", "as", "as2-repeat-d", "verify-k1", "verify-k3",
       "verify-k7", "generate", "guard-end"]
V8_PROMPT_COUNT = 16
V8_CHECKED_CAP = 512  # tools/w2/t13.sh: spec-generate token cap
T20B = ["b_prefill", "b_decode", "b_verify1", "b_verify3", "b_verify7"]


def load(p):
    def no_const(c):
        raise ValueError("non-finite number %s in %s" % (c, p))
    return json.loads(p.read_text(), parse_constant=no_const)


def num(v):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise ValueError("not a finite number: %r" % (v,))
    return v


def status(p, want, done=True):
    lines = p.read_text().split("\n")
    got = [l for l in lines if l.strip()]
    if got != ["%s rc=0" % w for w in want] + (["DONE"] if done else []):
        raise ValueError("%s: steps %s" % (p, got))


def num3(p):
    d = load(p)
    if d["passed"] is not True or d["complete"] is not True or d["problems"] or num(d["positions"]) != num(d["expected"]) or d["positions"] < 1:
        raise ValueError("%s: passed %s complete %s" % (p, d["passed"], d["complete"]))
    if not d["checks"] or not all(c["ok"] is True for c in d["checks"].values()):
        raise ValueError("%s: a check is not ok" % p)


def v4(w):
    n, a = load(w / "n0.json"), load(w / "astral_vs_llama.json")
    if num(a["positions"]) != num(n["positions"]) or a["positions"] != 2040:
        raise ValueError("V4 positions")
    lim_m, lim_p = max(2 * num(n["kld_mean"]), 0.005), max(2 * num(n["kld_p99"]), 0.05)
    if num(a["kld_mean"]) > lim_m or num(a["kld_p99"]) > lim_p or num(a["top1_agree_margin_ge_0.5"]) < 0.995:
        raise ValueError("V4 over the limit")
    return "KL mean %.5f (limit %.5f), p99 %.4f (limit %.4f)" % (a["kld_mean"], lim_m, a["kld_p99"], lim_p)


def v56(w):
    d = load(w / "v567.json")
    if d["V5"] is not True or d["V6"] is not True or sorted(r["i"] for r in d["rows"]) != list(range(16)):
        raise ValueError("V5 / V6")
    if not all(r["v5"] is True and r["v6"] is True and num(r["n_gen_checked"]) > 0 for r in d["rows"]):
        raise ValueError("V5 / V6 row")


def v8(w):
    fs = {f.name: f for f in (w / "t13").glob("spec_*.txt")}
    want = {"spec_p%02d.txt" % i for i in range(V8_PROMPT_COUNT)}
    if fs.keys() != want:
        raise ValueError("V8: missing=%s unexpected=%s" % (sorted(want - fs.keys()), sorted(fs.keys() - want)))
    for name, f in sorted(fs.items()):
        m = re.search(r"!= plain argmax at (\d+) / (\d+) positions, largest logit gap ([0-9.]+)\s*$", f.read_text())
        if not m:
            raise ValueError("V8: %s missing or malformed summary" % name)
        mismatches, checked = int(m[1]), int(m[2])
        if not (0 <= mismatches <= checked <= V8_CHECKED_CAP and checked > 0):
            raise ValueError("V8: %s invalid counts %d / %d (cap %d)" % (name, mismatches, checked, V8_CHECKED_CAP))
        if num(float(m[3])) > 1.0:
            raise ValueError("V8: %s logit gap exceeds 1.0" % name)


def t19(c):
    status(c / "STATUS", T19)
    if (c / "verify-model.txt").read_text().rstrip().split("\n")[-1] != "PASS":
        raise ValueError("V3")
    if (c / "repeat.txt").read_text().split("\n")[:2] != ["astral %s repeat: 0 of 208 differ" % k for k in ("step", "prefill")]:
        raise ValueError("repeat")
    v = (c / "verdicts.txt").read_text()
    for s in "abc":
        if len(re.findall(r"^num-3 set %s rc=0$" % s, v, re.M)) != 1:
            raise ValueError("num-3 set %s" % s)
        num3(c / ("num3_%s.json" % s))


def t20(t):
    status(t / "STATUS", T20)
    if (t / "repeat.txt").read_text().strip() != "astral set-d repeat: 0 of 184 files differ":
        raise ValueError("T20 repeat")
    v = (t / "verdicts.txt").read_text()
    for s in T20B:
        if len(re.findall(r"^num-3 %s rc=0$" % s, v, re.M)) != 1:
            raise ValueError("num-3 %s" % s)
        num3(t / ("num3_%s.json" % s))
    for s in ("d_prefill", "d_decode"):
        d = load(t / ("num3_%s.json" % s))
        if d["complete"] is not True or d["problems"]:
            raise ValueError("%s incomplete" % s)


def judge(w, c, t, since=None):
    bad, notes = [], []
    if since:
        for d in (w, c, t):
            m = re.search(r"\d{8}T\d{6}Z", d.name)
            if not m or m[0] < since:
                bad.append("stale run %s" % d)
    for name, f in (("W2", lambda: status(w / "STATUS", W2, False)), ("V4", lambda: v4(w)), ("V5/V6", lambda: v56(w)),
                    ("V8", lambda: v8(w)), ("V3/num-3/repeat", lambda: t19(c)), ("T20", lambda: t20(t))):
        try:
            r = f()
            notes.append("%s PASS%s" % (name, " " + r if r else ""))
        except Exception as e:  # anything unreadable is a failure
            bad.append("%s: %s: %s" % (name, type(e).__name__, e))
    return bad, notes


def small(src, dst):
    shutil.copytree(src, dst, ignore=lambda d, fs: [f for f in fs if f.endswith((".f32", ".bin", ".jsonl"))])


def selftest(w, c, t):
    def sub(f, a, b):
        def go(d):
            p = d / f
            s = p.read_text()
            assert a in s, (f, a)
            p.write_text(s.replace(a, b, 1))
        return go
    rm = lambda f: (lambda d: (d / f).unlink())
    def drop_row(d):
        p = d / "v567.json"
        j = json.loads(p.read_text())
        j["rows"].pop()
        p.write_text(json.dumps(j))
    def nan(d):
        p = d / "astral_vs_llama.json"
        j = json.loads(p.read_text())
        j["kld_mean"] = float("nan")
        p.write_text(json.dumps(j))
    def v8_counts(mismatches, checked):
        def go(d):
            (d / "t13/spec_p00.txt").write_text(
                "spec != plain argmax at %d / %d positions, largest logit gap 0.500\n" % (mismatches, checked))
        return go
    def v8_wrong_id(d):
        (d / "t13/spec_p15.txt").rename(d / "t13/spec_p99.txt")
    cases = [(0, "missing V4", rm("astral_vs_llama.json")), (0, "NaN KL", nan), (0, "V4 KL", sub("astral_vs_llama.json", '"kld_mean": 0.00', '"kld_mean": 0.90')),
             (0, "step failed", sub("STATUS", "n0 rc=0", "n0 rc=1")), (0, "15 rows", drop_row), (0, "V8 missing", lambda d: sorted((d / "t13").glob("spec_*.txt"))[3].unlink()),
             (0, "V8 wrong ID", v8_wrong_id), (0, "V8 overchecked", v8_counts(0, 513)),
             (0, "V8 overcount", v8_counts(513, 512)),
             (0, "V8 gap", lambda d: sub("t13/" + sorted((d / "t13").glob("spec_*.txt"))[0].name, "largest logit gap 0.", "largest logit gap 7.")(d)),
             (1, "V3", sub("verify-model.txt", "PASS", "FAIL")), (1, "repeat", sub("repeat.txt", "0 of 208", "1 of 208")),
             (1, "verdict missing", sub("verdicts.txt", "num-3 set b rc=0", "")), (1, "num3 not passed", sub("num3_c.json", '"passed": true', '"passed": false')),
             (2, "truncated json", lambda d: (d / "num3_b_decode.json").write_text("{")), (2, "no DONE", sub("STATUS", "DONE", "")),
             (2, "verify7 failed", sub("verdicts.txt", "b_verify7 rc=0", "b_verify7 rc=1")), (2, "D missing", rm("num3_d_decode.json"))]
    ok = True
    for which, name, f in cases:
        with tempfile.TemporaryDirectory() as tmp:
            ds = [Path(tmp) / ("%d-" % i + d.name) for i, d in enumerate((w, c, t))]
            for s, d in zip((w, c, t), ds):
                small(s, d)
            if judge(*ds)[0]:
                print("selftest: the undamaged copy already fails")
                return False
            f(ds[which])
            caught = bool(judge(*ds)[0])
        print("selftest %-18s %s" % (name, "caught" if caught else "MISSED"))
        ok &= caught
    return ok


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("runs", type=Path)
    ap.add_argument("--since")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    try:
        w, c, t = (Path((a.runs / p).read_text().strip()) for p in ("w2/LATEST", "t19/LATEST_C", "t20/LATEST"))
    except OSError as e:
        print("G2 FAIL:", e)
        return 1
    bad, notes = judge(w, c, t, a.since)
    print("\n".join(notes + ["FAIL " + b for b in bad]))
    print("G2", "FAIL" if bad else "PASS")
    return 0 if not bad and (not a.selftest or selftest(w, c, t)) else 1


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""T51: fail-closed verdict over a G2's raw outputs (t16_g2.sh). Every expected step, file and
number must be present and finite; anything missing, extra-failed, unparsable or older than --since
is a failure. T14 (speed) is not judged here; set D of T20 is a known FAIL and only has to be
complete. --selftest damages copies of the run and requires a failure for each.
usage: g2_judge.py RUNS_DIR --teacher-judge ENGINE_SCRIPT [--since YYYYmmddTHHMMSSZ] [--selftest]"""
import argparse
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

W2 = ["pip", "llama-ub1", "n0-builtin", "astral-dump", "n0", "astral-kld", "refseq", "v567", "guard-end"]
T19 = ["guard-start", "ids-c", "cseq", "manifest", "ll-single", "ll-batch", "as1", "as2", "verify-model", "generate", "guard-end"]
T20 = ["guard-start", "ids", "bseq", "manifest", "ll-single", "ll-batch", "as", "as2-repeat-d", "verify-k1", "verify-k3",
       "verify-k7", "generate", "guard-end"]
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


def v56(w, contract, teacher_judge, report="v567.json"):
    d = load(w / report)
    prompts = contract["prompt_lengths"]
    if teacher_judge:
        run = subprocess.run([sys.executable, "-I", str(teacher_judge), str(w / "seq"), "--v56-only"],
                             check=True, text=True, capture_output=True)
        if json.loads(run.stdout) != d or d["policy"] != "tfv-2" or d["pass"] is not True or d["errors"]:
            raise ValueError("V5 / V6 stored report differs from raw rejudge")
    if d["V5"] is not True or d["V6"] is not True:
        raise ValueError("V5 / V6")
    seen = set()
    for row in d["rows"]:
        i = row["i"]
        if type(i) is not int or not 0 <= i < len(prompts) or i in seen:
            raise ValueError("V5 / V6 incorrect or duplicate case")
        seen.add(i)
        plen, count = prompts[i], contract["v56_tokens"]
        if row["v5"] is not True or row["v6"] is not True or row["plen"] != plen or row["n_gen_checked"] != count:
            raise ValueError(f"V5 / V6 invalid coverage for case {i}")
        if teacher_judge and row["generated_range"] != [plen - 1, plen + count - 2]:
            raise ValueError(f"V5 / V6 incorrect generated positions for case {i}")
        positions = {}
        for disagreement in row["disagree"]:
            pos = disagreement["gen_pos"]
            if type(pos) is not int or not 0 <= pos < count or pos in positions:
                raise ValueError(f"V5 / V6 invalid disagreement position {pos} for case {i}")
            positions[pos] = num(disagreement["ref_margin"])
            if not 0 <= positions[pos] <= 1 or not 0 <= num(disagreement["astral_margin"]) <= 1:
                raise ValueError(f"V6 exceeds margin for case {i}")
        first = min(positions, default=None)
        if row["v5_first_div"] != first or (first is not None and first < 128 and positions[first] >= 0.5 and (teacher_judge or positions[first] != 0.5)):
            raise ValueError(f"V5 / V6 conflicting first disagreement for case {i}")
    if seen != set(range(len(prompts))):
        raise ValueError(f"V5 / V6 missing cases {sorted(set(range(len(prompts))) - seen)}")


def v8(w, contract, archived=False):
    count = contract["v8_tokens"]
    t13 = w / "t13"
    want = {f"spec_p{i:02d}.txt" for i in range(len(contract["prompt_lengths"]))}
    if archived and not t13.exists():
        lines = (w / "t13_v8.txt").read_text().splitlines()
        if len(lines) != 2 * len(want) or any(not re.fullmatch(
            r"plain decode 511 tok at [0-9.]+ tok/s; spec output equals plain greedy for the first \d+ / 512 tokens", line
        ) for line in lines[::2]):
            raise ValueError("V8: malformed archived ordered summaries")
        records = list(zip(sorted(want), lines[1::2]))
    else:
        fs = {f.name: f for f in t13.glob("spec_*.txt")}
        if fs.keys() != want:
            raise ValueError("V8: missing=%s unexpected=%s" % (sorted(want - fs.keys()), sorted(fs.keys() - want)))
        records = [(name, f.read_text()) for name, f in sorted(fs.items())]
    if not archived:
        manifest = load(w / "seq/manifest.json")
        prompts = {case["i"]: case["ids"] for case in manifest["cases"]}
        for i in range(len(contract["prompt_lengths"])):
            ids = list(map(int, (t13 / f"p{i:02d}.ids").read_text().split()))
            if ids != prompts[i]:
                raise ValueError(f"V8: case {i} IDs differ from frozen input")
        status(t13 / "STATUS", [f"p{i:02d}" for i in range(len(prompts))])
    for name, contents in records:
        rows = [ln.strip() for ln in contents.splitlines() if "!= plain argmax" in ln]
        m = re.fullmatch(r"(?:teacher-forced: spec token |spec )!= plain argmax at (\d+) / (\d+) positions, largest logit gap (\S+)", rows[0]) if len(rows) == 1 else None
        if not m:
            raise ValueError(f"V8: {name} missing or malformed summary")
        mismatches, checked = int(m[1]), int(m[2])
        if checked != count or not 0 <= mismatches <= count:
            raise ValueError(f"V8: {name} invalid counts {mismatches} / {checked}, expected {count}")
        gap = num(float(m[3]))
        if not 0 <= gap <= contract["v8_max_gap"]:
            raise ValueError(f"V8: {name} logit gap exceeds {contract['v8_max_gap']} or is negative")
        if not archived:
            keys = [ln for ln in contents.splitlines() if ln.startswith("spec tokens:")]
            if len(keys) != 1:
                raise ValueError(f"V8: {name} missing or duplicate continuation")
            tokens = json.loads(keys[0].removeprefix("spec tokens:"))
            if len(tokens) != count or any(type(t) is not int or not 0 <= t < 2**32 for t in tokens):
                raise ValueError(f"V8: {name} invalid continuation")
            positions = {}
            for line in contents.splitlines():
                if not line.startswith("teacher-forced pos"):
                    continue
                position = re.fullmatch(r"teacher-forced pos (\d+): token (\d+) argmax (\d+) gap (\S+)", line)
                if not position:
                    raise ValueError(f"V8: {name} malformed score row")
                pos, token, argmax = map(int, position.groups()[:3])
                row_gap = num(float(position[4]))
                if (pos in positions or pos >= count or token != tokens[pos]
                        or not 0 <= argmax < 2**32 or not 0 <= row_gap <= contract["v8_max_gap"]
                        or (argmax == token and row_gap != 0)):
                    raise ValueError(f"V8: {name} invalid score position {pos}")
                positions[pos] = (token != argmax, row_gap)
            if (len(positions) != count or sum(diff for diff, _ in positions.values()) != mismatches
                    or abs(max(g for _, g in positions.values()) - gap) > 0.000501):
                raise ValueError(f"V8: {name} incomplete or inconsistent positional evidence")



def v3(path, *, archived=False):
    lines = path.read_text().rstrip().splitlines()
    if not lines or lines[-1] != "PASS" or lines.count("prefill:") != 1:
        raise ValueError("V3: missing prefill boundary or final PASS")
    boundary = lines.index("prefill:")
    decode, prefill = lines[:boundary], lines[boundary + 1:-1]
    coverage = [line for line in lines if line.startswith("verify-model coverage:")]
    expected_coverage = ["verify-model coverage: slots 48, rows per layer 5, layer width 2304, terminal rows 1, vocab 200058"]
    if (not archived or coverage) and coverage != expected_coverage:
        raise ValueError("V3: missing or invalid A1 coverage from verify-model")
    # A1's frozen G2 topology has 48 visited slots; their print order can differ by arm.
    want = set(range(48))
    for arm, stage in (("decode", decode), ("prefill", prefill)):
        slots = set()
        for line in (line for line in stage if line.startswith("l_out-")):
            m = re.fullmatch(r"l_out-(\d+)\s+max\|d\|\s+(\S+)\s+sum astral\s+(\S+)\s+llama\.cpp\s+(\S+)(?:\s+\(rel (\S+)\))?\s+ok", line)
            if not m or int(m[1]) in slots:
                raise ValueError("V3 %s: malformed, duplicate or failed layer line %s" % (arm, line))
            slots.add(int(m[1]))
            metrics = [num(float(value)) for value in m.groups()[1:] if value is not None]
            if metrics[0] < 0 or (m[5] and metrics[-1] < 0):
                raise ValueError("V3 %s: invalid layer metrics %s" % (arm, line))
        if slots != want:
            raise ValueError("V3 %s: missing slots %s unexpected slots %s" % (arm, sorted(want - slots), sorted(slots - want)))
        prefix = "decode  result_output" if arm == "decode" else "result_output"
        output = [line for line in stage if line.startswith(prefix)]
        m = re.fullmatch(re.escape(prefix) + r"\s+max\|d\|\s+(\S+)\s+sum astral\s+(\S+)\s+llama\.cpp\s+(\S+)", output[0]) if len(output) == 1 else None
        if not m:
            raise ValueError("V3 %s: missing or malformed terminal logits" % arm)
        gap, _, _ = (num(float(value)) for value in m.groups())
        # The printed prefill gap is rounded; the engine applies its strict gate before rounding.
        if gap < 0 or (arm == "prefill" and gap > 0.25):
            raise ValueError("V3 %s: terminal logit gap %s" % (arm, gap))
    picks = re.findall(r"^prefill greedy next token: (\d+) \(decode path: (\d+)\)$", "\n".join(prefill), re.M)
    terminal_pick = re.findall(r"^greedy next token after the prompt: (\d+)$", "\n".join(prefill), re.M)
    if len(picks) != 1 or terminal_pick != [picks[0][0]] or picks[0][0] != picks[0][1]:
        raise ValueError("V3: missing or inconsistent greedy picks")


def t19(c):
    status(c / "STATUS", T19)
    v3(c / "verify-model.txt")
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


def judge(w, c, t, contract, teacher_judge, since=None):
    bad, notes = [], []
    if since:
        for d in (w, c, t):
            m = re.search(r"\d{8}T\d{6}Z", d.name)
            if not m or m[0] < since:
                bad.append("stale run %s" % d)
    for name, f in (("W2", lambda: status(w / "STATUS", W2, False)), ("V4", lambda: v4(w)), ("V5/V6", lambda: v56(w, contract, teacher_judge)),
                    ("V8", lambda: v8(w, contract)), ("V3/num-3/repeat", lambda: t19(c)), ("T20", lambda: t20(t))):
        try:
            r = f()
            notes.append("%s PASS%s" % (name, " " + r if r else ""))
        except Exception as e:  # anything unreadable is a failure
            bad.append("%s: %s: %s" % (name, type(e).__name__, e))
    return bad, notes


def small(src, dst):
    shutil.copytree(src, dst, ignore=lambda d, fs: [f for f in fs if f.endswith((".f32", ".bin", ".jsonl"))])


def selftest(w, c, t, contract, teacher_judge):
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
             (0, "V8 overcount", v8_counts(513, 512)), (0, "V8 short", v8_counts(0, 1)),
             (0, "V8 NaN", sub("t13/spec_p00.txt", "largest logit gap 0.", "largest logit gap nan")),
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
            if judge(*ds, contract, teacher_judge)[0]:
                print("selftest: the undamaged copy already fails")
                return False
            f(ds[which])
            caught = bool(judge(*ds, contract, teacher_judge)[0])
        print("selftest %-18s %s" % (name, "caught" if caught else "MISSED"))
        ok &= caught
    return ok


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("runs", type=Path, nargs="?")
    ap.add_argument("--teacher-judge", type=Path)
    ap.add_argument("--since")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--archive", type=Path, help="rejudge retained V5/V6 and V8 only")
    a = ap.parse_args()
    contract = load(Path(__file__).with_name("g2_cases.json"))
    if a.archive:
        if a.runs or a.teacher_judge or a.since or a.selftest:
            ap.error("--archive is a standalone rejudge of retained coverage and tolerance")
        try:
            v56(a.archive, contract, None, "v567.json" if (a.archive / "v567.json").exists() else "w2_v567.json")
            v8(a.archive, contract, archived=True)
        except (OSError, ValueError, TypeError, KeyError) as err:
            print("Archived V5/V6 and V8 FAIL:", err)
            return 1
        print("Archived V5/V6 and V8 PASS")
        return 0
    if not a.runs or not a.teacher_judge:
        ap.error("live validation requires RUNS_DIR and --teacher-judge")
    try:
        w, c, t = (Path((a.runs / p).read_text().strip()) for p in ("w2/LATEST", "t19/LATEST_C", "t20/LATEST"))
    except OSError as e:
        print("G2 FAIL:", e)
        return 1
    bad, notes = judge(w, c, t, contract, a.teacher_judge, a.since)
    print("\n".join(notes + ["FAIL " + b for b in bad]))
    print("G2", "FAIL" if bad else "PASS")
    return 0 if not bad and (not a.selftest or selftest(w, c, t, contract, a.teacher_judge)) else 1


if __name__ == "__main__":
    sys.exit(main())

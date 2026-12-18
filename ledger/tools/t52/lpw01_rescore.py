#!/usr/bin/env python3
"""T52 LPW01: rescore the archived answers inside sandbox.py (v3.0.68; the frozen lpw_data.py and the archived answers are unchanged,
only the execution of the model's code moved into the sandbox). usage: lpw01_rescore.py RESULTS_DIR   (4090, non-root)
Prints the frozen-key totals (must equal 94 / 114 / 117 / 117) and the post-hoc subset that v3.0.64 left out."""
import json
import os
import re
import sys

sys.dont_write_bytecode = True
import lpw_data as D
import sandbox

base = sys.argv[1].rstrip("/") + "/"
calls = [0]


def run_code(src, tests, timeout=12):
    calls[0] += 1
    rc, out, err = sandbox.run({"s.py": src, "t.json": json.dumps(tests), "h.py": D.HARNESS},
                               ["/usr/bin/python3", "-I", "-S", "-B", "/work/h.py", "/work/s.py", "/work/t.json"], timeout=timeout)
    m = re.search(r"RESULT (\d+) (\d+)", out)
    return bool(m) and m.group(1) == m.group(2)


D.run_code = run_code
probs = {p["id"]: p for p in D.build()}
RUNS = ("r1", "r2", "r3", "r3b")
R = {n: {r["id"]: r for r in map(json.loads, open(base + n + ".jsonl"))} for n in RUNS}
gold_bad = [i for i in probs if not D.score(probs[i], D.gold(probs[i]))]
print("gold answers that fail in the sandbox: %s (control, must be empty)" % gold_bad)
broken_ok = [i for i in probs if D.score(probs[i], D.broken(probs[i]))]
print("broken answers that pass: %s (control, must be empty)" % broken_ok)
S = {n: {i: D.score(probs[i], R[n][i].get("content") or "") for i in probs} for n in RUNS}
tot = {n: sum(S[n].values()) for n in RUNS}
print("frozen key:", tot, "expected 94 / 114 / 117 / 117:", [tot[n] for n in RUNS] == [94, 114, 117, 117])


def place(n, i):
    if probs[i]["family"] != "retr":
        return S[n][i]
    m = re.findall(r"ANSWER:\s*(.+?)\s*\|", R[n][i].get("content") or "")
    return int(bool(m) and m[-1].strip().strip("<>") == probs[i]["answer"]["place"])


use = [i for i in probs if all(R[n][i].get("finish") != "length" for n in ("r1", "r2", "r3"))]
for label, ids, fn in (("all, frozen key", list(probs), lambda n, i: S[n][i]), ("all, retrieval place only", list(probs), place),
                       ("untruncated in R1/R2/R3, frozen key", use, lambda n, i: S[n][i]), ("untruncated in R1/R2/R3, retrieval place only", use, place)):
    T = {n: {i: fn(n, i) for i in ids} for n in ("r1", "r2", "r3")}
    fam = {f: sum(T["r3"][i] - T["r1"][i] for i in ids if probs[i]["family"] == f) for f in ("math", "code", "struct", "retr")}
    print("%-46s n=%d totals %s  R3-R1 %+d %s  R3-R2 %+d" % (label, len(ids), {n: sum(T[n].values()) for n in T},
          sum(T["r3"][i] - T["r1"][i] for i in ids), fam, sum(T["r3"][i] - T["r2"][i] for i in ids)))
print("sandboxed executions:", calls[0])
ok = not gold_bad and not broken_ok and [tot[n] for n in RUNS] == [94, 114, 117, 117]
print("RESCORE", "PASS" if ok else "FAIL")
sys.exit(0 if ok else 1)

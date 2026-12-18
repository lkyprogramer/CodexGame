#!/usr/bin/env python3
"""T55d (t55d_contract.json): held-out long-context check of the chance window against burst.

inputs CONTRACT RUN_DIR CORPUS_JSON   write RUN_DIR/inputs/<bucket>_<i>.ids (windows of the corpus)
plan CONTRACT                         one line per case: name bucket i n kv8 armA armB
sum CONTRACT RUN_DIR                  validate the raw outputs and print the frozen verdict (exit 0 PASS / NO_BENEFIT)
Parsing, case order and arm order are t55c_sum.py's.
"""
import importlib.util
import json
import statistics
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("t55c_sum", HERE / "t55c_sum.py")
C = importlib.util.module_from_spec(spec)
spec.loader.exec_module(C)


def cmd_sum(c, o):
    o = Path(o)
    num, n, reps = c["numbers"], c["generate_tokens"], c["numbers"]["reps"]
    want = c["executable"].split("sha256 ")[1].split(",")[0]
    got_sha = (o / "executable.sha256").read_text().split()[0] if (o / "executable.sha256").is_file() else "missing"
    problems, rows = [], []
    for i, k in enumerate(C.cases(c)):
        r = {"case": k}
        for arm in C.arms(i):
            got = C.parse(o / "gen" / f"{k['name']}_{arm}.txt", n, reps)
            if isinstance(got, str):
                problems.append(got)
                break
            r[arm] = got
        else:
            rows.append(r)
    print(f"executable sha256 {got_sha} ({'equals' if got_sha == want else 'DIFFERS from'} the T55c one)")
    for p in problems:
        print("INVALID:", p)
    if problems:
        print("T55d verdict: INVALID")
        return 1
    diff, by, engaged = [], {}, 0
    print("case       burst -> chance tok/s (median of runs)   rounds burst -> chance   identical   k sequence differs")
    for r in rows:
        k = r["case"]
        (rb, tb), (rc_, tc) = r["burst"], r["chance"]
        mb, mc = statistics.median(x["tps"] for x in rb), statistics.median(x["tps"] for x in rc_)
        if tb != tc:
            first = next(j for j, (a, b) in enumerate(zip(tb, tc)) if a != b)
            diff.append(f"{k['name']}: first difference at token {first}")
        kb, kc = C.ks(o / "gen" / f"{k['name']}_burst.rounds.jsonl"), C.ks(o / "gen" / f"{k['name']}_chance.rounds.jsonl")
        engaged += bool(kc) and kb != kc
        by.setdefault(k["bucket"], []).append(mc / mb)
        print(f"{k['name']:<10} {mb:7.1f} -> {mc:7.1f} ({mc / mb:.3f})   {rb[0]['rounds']} -> {rc_[0]['rounds']}   {tb == tc}   {bool(kc) and kb != kc}")
    means = {b["id"]: C.gmean(by.get(b["id"], [])) for b in c["buckets"]}
    overall = C.gmean(list(means.values()))
    print("bucket geometric means: " + ", ".join(f"{b} {v:.4f}" for b, v in means.items()) + f"; overall {overall:.4f}")
    print(f"cases where the chance arm's k sequence differs: {engaged}")
    for d in diff:
        print("identity:", d)
    if got_sha != want or engaged < 1:
        verdict = "FAIL"
    elif diff:
        verdict = "INVESTIGATE"
    elif all(v >= num["bucket_min"] for v in means.values()) and overall >= num["overall_min"]:
        verdict = "PASS"
    else:
        verdict = "NO_BENEFIT"
    print(f"T55d verdict: {verdict}")
    return 0 if verdict in ("PASS", "NO_BENEFIT") else 1


def main():
    cmd, c = sys.argv[1], json.loads(Path(sys.argv[2]).read_text())
    if cmd == "inputs":
        return C.cmd_inputs(c, sys.argv[3], None, sys.argv[4])
    if cmd == "plan":
        return C.cmd_plan(c)
    if cmd == "sum":
        return cmd_sum(c, sys.argv[3])
    sys.exit(f"unknown command {cmd}")


if __name__ == "__main__":
    sys.exit(main())

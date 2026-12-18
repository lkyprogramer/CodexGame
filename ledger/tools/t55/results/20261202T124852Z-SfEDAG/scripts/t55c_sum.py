"""T55 step 2 (t55c_contract.json): the chance-window policy against burst, greedy, DFlash2.

inputs CONTRACT RUN_DIR W2_T13_DIR CORPUS_JSON  write RUN_DIR/inputs/<bucket>_<i>.ids
plan CONTRACT                                    one line per case: name bucket i n kv8 armA armB
sum CONTRACT RUN_DIR                             validate the raw outputs and print the frozen verdict
                                                 (exit 0 PASS / NO_BENEFIT, 1 otherwise)
"""
import json
import math
import re
import statistics
import sys
from pathlib import Path

RUN = re.compile(r"^run (\d+): prefill (\d+) tok [0-9.]+ ms; decode (\d+) tok in ([0-9.]+) s = ([0-9.]+) tok/s; (\d+) rounds, ([0-9.]+) tokens/round, acceptance ([0-9.]+)% of (\d+) verified drafts$")


def cases(c):
    out = []
    for b in c["buckets"]:
        for i in range(len(b.get("prompts") or b["offsets"])):
            out.append({"name": f"{b['id']}_{i}", "bucket": b["id"], "i": i, "kv8": int(bool(b.get("kv8")))})
    return out


def arms(i):
    return ["burst", "chance"] if i % 2 == 0 else ["chance", "burst"]


def cmd_inputs(c, run, w2, corpus):
    out = Path(run) / "inputs"
    out.mkdir(parents=True, exist_ok=False)
    ids = json.loads(Path(corpus).read_text())
    for b in c["buckets"]:
        if "prompts" in b:
            for i, p in enumerate(b["prompts"]):
                (out / f"{b['id']}_{i}.ids").write_text((Path(w2) / f"{p}.ids").read_text())
        else:
            for i, off in enumerate(b["offsets"]):
                s = ids[off:off + b["len"]]
                if len(s) != b["len"]:
                    sys.exit(f"{b['id']} offset {off}: corpus too short")
                (out / f"{b['id']}_{i}.ids").write_text(" ".join(map(str, s)))
    print(f"{len(cases(c))} prompts")
    return 0


def cmd_plan(c):
    for i, k in enumerate(cases(c)):
        a1, a2 = arms(i)
        print(k["name"], k["bucket"], k["i"], c["generate_tokens"], k["kv8"], a1, a2)
    return 0


def parse(path, n, reps):
    rc = path.with_suffix(".rc")
    if not rc.is_file() or rc.read_text().strip() != "0":
        return f"{path.name}: rc not 0"
    if not path.is_file():
        return f"{path.name}: missing"
    runs, toks = {}, None
    for line in path.read_text(errors="replace").splitlines():
        m = RUN.match(line)
        if m:
            rep = int(m.group(1))
            if rep in runs:
                return f"{path.name}: run {rep} twice"
            runs[rep] = {"decode": int(m.group(3)), "tps": float(m.group(5)), "rounds": int(m.group(6))}
        elif line.startswith("spec tokens: "):
            if toks is not None:
                return f"{path.name}: two token lines"
            toks = json.loads(line[len("spec tokens: "):])
    if sorted(runs) != list(range(reps)):
        return f"{path.name}: runs {sorted(runs)}, want {reps}"
    if any(r["decode"] != n - 1 or r["tps"] <= 0 or r["rounds"] <= 0 for r in runs.values()):
        return f"{path.name}: a run decoded other than {n - 1} tokens"
    if not isinstance(toks, list) or len(toks) != n:
        return f"{path.name}: {0 if toks is None else len(toks)} spec tokens, want {n}"
    return [runs[i] for i in range(reps)], toks


def ks(path):
    if not path.is_file():
        return []
    return [json.loads(x)["k"] for x in path.read_text().splitlines() if x.strip()]


def gmean(xs):
    return math.exp(sum(math.log(x) for x in xs) / len(xs)) if xs else float("nan")


def cmd_sum(c, o):
    o = Path(o)
    num, n, reps = c["numbers"], c["generate_tokens"], c["numbers"]["reps"]
    problems, rows = [], []
    for i, k in enumerate(cases(c)):
        r = {"case": k}
        for arm in arms(i):
            got = parse(o / "gen" / f"{k['name']}_{arm}.txt", n, reps)
            if isinstance(got, str):
                problems.append(got)
                break
            r[arm] = got
        else:
            rows.append(r)
    unit = (o / "unit.rc").read_text().strip() if (o / "unit.rc").is_file() else "missing"
    unit_txt = (o / "unit.txt").read_text(errors="replace") if (o / "unit.txt").is_file() else ""
    unit_ok = unit == "0" and "chance_window_follows_the_chance_product ... ok" in unit_txt
    g_rc = (o / "t45_sha.rc").read_text().strip() if (o / "t45_sha.rc").is_file() else "missing"
    print(f"unit test rc {unit} ({'ran and passed' if unit_ok else 'not passed'}); t45_sha rc {g_rc}")
    for p in problems:
        print("INVALID:", p)
    if problems:
        print("T55c verdict: INVALID")
        return 1
    diff, by = [], {}
    k1 = 0
    print("case       burst -> chance tok/s (median of runs)   rounds burst -> chance   identical")
    for r in rows:
        k = r["case"]
        (rb, tb), (rc_, tc) = r["burst"], r["chance"]
        mb, mc = statistics.median(x["tps"] for x in rb), statistics.median(x["tps"] for x in rc_)
        if tb != tc:
            first = next(j for j, (a, b) in enumerate(zip(tb, tc)) if a != b)
            diff.append(f"{k['name']}: first difference at token {first}")
        by.setdefault(k["bucket"], []).append(mc / mb)
        if k["bucket"] == "short":
            k1 += sum(x == 1 for x in ks(o / "gen" / f"{k['name']}_chance.rounds.jsonl"))
        print(f"{k['name']:<10} {mb:7.1f} -> {mc:7.1f} ({mc / mb:.3f})   {rb[0]['rounds']} -> {rc_[0]['rounds']}   {tb == tc}")
    means = {b["id"]: gmean(by.get(b["id"], [])) for b in c["buckets"]}
    overall = gmean(list(means.values()))
    print("bucket geometric means: " + ", ".join(f"{b} {v:.4f}" for b, v in means.items()) + f"; overall {overall:.4f}")
    print(f"chance arm k = 1 rounds over the short bucket: {k1}")
    for d in diff:
        print("identity:", d)
    if not unit_ok or g_rc != "0" or k1 < 1:
        verdict = "FAIL"
    elif diff:
        verdict = "INVESTIGATE"
    elif means["short"] >= num["short_min"] and all(v >= num["bucket_min"] for b, v in means.items() if b != "short") and overall >= num["overall_min"]:
        verdict = "PASS"
    else:
        verdict = "NO_BENEFIT"
    print(f"T55c verdict: {verdict}")
    return 0 if verdict in ("PASS", "NO_BENEFIT") else 1


def main():
    cmd, c = sys.argv[1], json.loads(Path(sys.argv[2]).read_text())
    if cmd == "inputs":
        return cmd_inputs(c, *sys.argv[3:6])
    if cmd == "plan":
        return cmd_plan(c)
    if cmd == "sum":
        return cmd_sum(c, sys.argv[3])
    sys.exit(f"unknown command {cmd}")


if __name__ == "__main__":
    sys.exit(main())

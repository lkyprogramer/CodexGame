"""T54 step 2 (t54k_contract.json): C1K end-to-end gate.

inputs CONTRACT INPUTS_DIR  check every group's .ids against the T54 run's prompts.json
plan CONTRACT               one line per case: name group T top_p seed n k check armA rhoA armB rhoB
sum CONTRACT RUN_DIR        validate the raw outputs and print the frozen verdict
                            (exit 0 PASS / NO_BENEFIT, 1 otherwise)
"""
import hashlib
import json
import math
import re
import statistics
import sys
from pathlib import Path

RUN = re.compile(r"^run (\d+): prefill (\d+) tok [0-9.]+ ms; decode (\d+) tok in ([0-9.]+) s = ([0-9.]+) tok/s; (\d+) rounds, ([0-9.]+) tokens/round, acceptance ([0-9.]+)% of (\d+) verified drafts$")
PLAIN = re.compile(r"^plain decode \d+ tok at [0-9.]+ tok/s; spec output equals plain greedy for the first (\d+) / (\d+) tokens$")


def cases(c):
    out = []
    for fam in ("chat", "long", "tool"):
        for g in c["groups"][fam]:
            for s in c["settings"]:
                out.append({"name": f"{g}_{s['id']}", "group": g, "family": fam, "setting": s["id"], "T": s["temperature"], "top_p": s["top_p"]})
    return out


def arms(c, i):
    a = [("off", c["arms"]["off"]), ("on", c["arms"]["on"])]
    return a if i % 2 == 0 else a[::-1]


def cmd_inputs(c, d):
    d = Path(d)
    meta = {m["group"]: m for m in json.loads((d / "prompts.json").read_text())}
    bad = 0
    for fam in ("chat", "long", "tool"):
        for g in c["groups"][fam]:
            f = d / f"{g}.ids"
            if g not in meta or not f.is_file():
                print(f"{g}: missing")
                bad += 1
                continue
            h = hashlib.sha256(f.read_bytes()).hexdigest()
            ok = h == meta[g]["sha256"]
            bad += not ok
            print(f"{g}: {'ok' if ok else 'MISMATCH'} {h[:16]} len {meta[g]['prompt_len']}")
    return 1 if bad else 0


def cmd_plan(c):
    for i, k in enumerate(cases(c)):
        (a1, r1), (a2, r2) = arms(c, i)
        chk = int(k["name"] in c["check_cases"])
        print(k["name"], k["group"], k["T"], k["top_p"], c["seed"], c["generate_tokens"], c["draft"]["k"], chk, a1, r1, a2, r2)
    return 0


def parse(path, n, reps, check):
    """(runs, tokens, plain) of one arm's output, or an error string."""
    if not path.with_suffix(".rc").is_file() or path.with_suffix(".rc").read_text().strip() != "0":
        return f"{path.name}: rc not 0"
    if not path.is_file():
        return f"{path.name}: missing"
    runs, toks, plain = {}, None, None
    for line in path.read_text(errors="replace").splitlines():
        m = RUN.match(line)
        if m:
            rep = int(m.group(1))
            if rep in runs:
                return f"{path.name}: run {rep} twice"
            runs[rep] = {"decode": int(m.group(3)), "s": float(m.group(4)), "tps": float(m.group(5)), "rounds": int(m.group(6)), "tpr": float(m.group(7))}
        elif line.startswith("spec tokens: "):
            if toks is not None:
                return f"{path.name}: two token lines"
            toks = json.loads(line[len("spec tokens: "):])
        elif PLAIN.match(line):
            m = PLAIN.match(line)
            plain = (int(m.group(1)), int(m.group(2)))
    if sorted(runs) != list(range(reps)):
        return f"{path.name}: runs {sorted(runs)}, want {reps}"
    if any(r["decode"] != n - 1 or r["tps"] <= 0 or r["rounds"] <= 0 for r in runs.values()):
        return f"{path.name}: a run decoded other than {n - 1} tokens"
    if not isinstance(toks, list) or len(toks) != n:
        return f"{path.name}: {0 if toks is None else len(toks)} spec tokens, want {n}"
    if check and plain is None:
        return f"{path.name}: plain check missing"
    if not check and plain is not None:
        return f"{path.name}: unexpected plain check"
    return [runs[i] for i in range(reps)], toks, plain


def selftest(o):
    rc = (o / "selftest.rc").read_text().strip() if (o / "selftest.rc").is_file() else "missing"
    lines = (o / "selftest.txt").read_text(errors="replace").splitlines() if (o / "selftest.txt").is_file() else []
    fails = [l for l in lines if l.startswith("FAIL")]
    c1k = [l for l in lines if l.startswith("PASS") and "astral_df2_select" in l and "C1K T " in l]
    greedy = [l for l in lines if l.startswith("PASS") and "astral_df2_select" in l and "greedy: " in l]
    ok = rc == "0" and not fails and len(c1k) == 4 and len(greedy) == 1
    return ok, f"selftest rc {rc}, {len(fails)} FAIL lines, C1K cases passed {len(c1k)} / 4, greedy case {len(greedy)} / 1"


def gmean(xs):
    return math.exp(sum(math.log(x) for x in xs) / len(xs)) if xs else float("nan")


def cmd_sum(c, o):
    o = Path(o)
    num, n, reps = c["numbers"], c["generate_tokens"], c["numbers"]["reps"]
    problems, rows = [], []
    for i, k in enumerate(cases(c)):
        r = {"case": k, "check": k["name"] in c["check_cases"]}
        for arm, _ in arms(c, i):
            got = parse(o / "gen" / f"{k['name']}_{arm}.txt", n, reps, r["check"])
            if isinstance(got, str):
                problems.append(got)
                break
            r[arm] = got
        else:
            rows.append(r)
    st_ok, st_line = selftest(o)
    g_rc = (o / "t45_sha.rc").read_text().strip() if (o / "t45_sha.rc").is_file() else "missing"
    print(st_line)
    print(f"t45_sha rc {g_rc}")
    for p in problems:
        print("INVALID:", p)
    if problems:
        print("T54k verdict: INVALID")
        return 1
    diff = []
    by = {"chat": {}, "long": {}, "tool": {}}
    print("case        on/off tok/s (median of runs)   tokens/round off -> on   identical   plain check off / on")
    for r in rows:
        k = r["case"]
        (ro, to, po), (rn, tn, pn) = r["off"], r["on"]
        mo, mn = statistics.median(x["tps"] for x in ro), statistics.median(x["tps"] for x in rn)
        tpo, tpn = statistics.median(x["tpr"] for x in ro), statistics.median(x["tpr"] for x in rn)
        same = to == tn
        if not same:
            first = next(j for j, (a, b) in enumerate(zip(to, tn)) if a != b)
            diff.append(f"{k['name']}: first difference at token {first}")
        by[k["family"]].setdefault(k["setting"], []).append(mn / mo)
        pc = f"{po[0]}/{po[1]} / {pn[0]}/{pn[1]}" if r["check"] else "-"
        print(f"{k['name']:<11} {mo:7.1f} -> {mn:7.1f} ({mn / mo:.3f})   {tpo:.2f} -> {tpn:.2f}   {same}   {pc}")
    chat_all = [x for v in by["chat"].values() for x in v]
    chat = gmean(chat_all)
    per = {s: gmean(v) for s, v in sorted(by["chat"].items())}
    long_ = gmean([x for v in by["long"].values() for x in v])
    tool = gmean([x for v in by["tool"].values() for x in v])
    print(f"chat geometric mean on/off {chat:.4f} over {len(chat_all)} cases (gate {num['chat_min']}); by setting " + ", ".join(f"{s} {v:.4f}" for s, v in per.items()) + f" (gate {num['setting_min']})")
    print(f"long geometric mean {long_:.4f} (gate {num['long_min']}); tool (reported) {tool:.4f}")
    for d in diff:
        print("identity:", d)
    if not st_ok or g_rc != "0":
        verdict = "FAIL"
    elif diff:
        verdict = "INVESTIGATE"
    elif len(chat_all) == 48 and chat >= num["chat_min"] and all(v >= num["setting_min"] for v in per.values()) and len(per) == 3 and long_ >= num["long_min"]:
        verdict = "PASS"
    else:
        verdict = "NO_BENEFIT"
    print(f"T54k verdict: {verdict}")
    return 0 if verdict in ("PASS", "NO_BENEFIT") else 1


def main():
    cmd, c = sys.argv[1], json.loads(Path(sys.argv[2]).read_text())
    if cmd == "inputs":
        return cmd_inputs(c, sys.argv[3])
    if cmd == "plan":
        return cmd_plan(c)
    if cmd == "sum":
        return cmd_sum(c, sys.argv[3])
    sys.exit(f"unknown command {cmd}")


if __name__ == "__main__":
    sys.exit(main())

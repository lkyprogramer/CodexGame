#!/usr/bin/env python3
"""T54-FB (fb_contract.json): acceptance of a final binary on sampled and greedy DFlash2 requests.
usage: fb_sum.py plan CONTRACT          one line per run: name arm input sample env...
       fb_sum.py sum CONTRACT RUN_DIR   verdict (exit 0 PASS, 1 otherwise)"""
import json
import re
import sys
from pathlib import Path

RUN = re.compile(r"^run (\d+): prefill (\d+) tok [0-9.]+ ms; decode (\d+) tok in ([0-9.]+) s = ([0-9.]+) tok/s; (\d+) rounds")
PLAIN = re.compile(r"^plain decode \d+ tok at [0-9.]+ tok/s; spec output equals plain greedy for the first (\d+) / (\d+) tokens$")


def plan(c):
    out = []
    names = sorted(c["arms"])
    for i, k in enumerate(c["cases"]):
        s = "-"
        if k["setting"]:
            t, tp = c["settings"][k["setting"]]
            s = f"{t},{tp},{c['seed']}"
        for arm in (names if i % 2 == 0 else names[::-1]):
            env = " ".join(f"{a}={b}" for a, b in sorted(c["arms"][arm].items()))
            out.append(f"{k['name']} {arm} {k['input']} {s} {env}".rstrip())
    return out


def parse(base, n):
    f, rc, log = Path(str(base) + ".txt"), Path(str(base) + ".rc"), Path(str(base) + ".rounds.jsonl")
    if not rc.is_file() or rc.read_text().strip() != "0" or not f.is_file():
        return f"{f.name}: missing or rc not 0"
    runs, toks, plain = [], None, None
    for line in f.read_text(errors="replace").splitlines():
        if RUN.match(line):
            m = RUN.match(line)
            runs.append({"decode": int(m.group(3)), "tps": float(m.group(5)), "rounds": int(m.group(6))})
        elif line.startswith("spec tokens: "):
            toks = json.loads(line[len("spec tokens: "):])
        elif PLAIN.match(line):
            m = PLAIN.match(line)
            plain = (int(m.group(1)), int(m.group(2)))
    if len(runs) != 1 or runs[0]["decode"] != n - 1:
        return f"{f.name}: want one run of {n - 1} decoded tokens, got {runs}"
    if not isinstance(toks, list) or len(toks) != n:
        return f"{f.name}: spec tokens missing or not {n}"
    if plain is None:
        return f"{f.name}: no plain-decoding check line"
    rows = [json.loads(x) for x in log.read_text().splitlines() if x.strip()] if log.is_file() else []
    if not rows:
        return f"{f.name}: empty round log"
    return {"run": runs[0], "toks": toks, "plain": plain, "rounds": [(r["pos"], r["k"], r["acc"]) for r in rows]}


def summary(c, o):
    o = Path(o)
    n = c["generate_tokens"]
    bad, lines, fails = [], [], []
    sha = (o / "executable.sha256").read_text().split()[0] if (o / "executable.sha256").is_file() else ""
    if sha != c["executable"]["sha256"]:
        fails.append(f"executable sha256 {sha or 'missing'} differs from the contract")
    lines.append("case        expect    c1k0 -> default tok/s   rounds   plain    identical   rounds differ")
    for k in c["cases"]:
        got = {arm: parse(o / "gen" / f"{k['name']}_{arm}", n) for arm in c["arms"]}
        errs = [g for g in got.values() if isinstance(g, str)]
        if errs:
            bad += errs
            continue
        a, b = got["c1k0"], got["default"]
        differ = a["rounds"] != b["rounds"]
        plain_ok = all(g["plain"] == (n, n) for g in (a, b))
        ident = a["toks"] == b["toks"]
        lines.append(f"{k['name']:<11} {k['expect']:<8} {a['run']['tps']:7.1f} -> {b['run']['tps']:7.1f}   {len(a['rounds'])} -> {len(b['rounds'])}   {a['plain'][0]}/{b['plain'][0]}   {ident}   {differ}")
        if not plain_ok:
            fails.append(f"{k['name']}: spec output differs from plain decode ({a['plain']}, {b['plain']})")
        if not ident:
            first = next((j for j, (x, y) in enumerate(zip(a["toks"], b["toks"])) if x != y), None)
            fails.append(f"{k['name']}: arms differ at token {first}")
        if k["expect"] == "engaged" and not differ:
            fails.append(f"{k['name']}: C1K did not change the rounds of a sampled request")
        if k["expect"] == "same" and differ:
            fails.append(f"{k['name']}: rounds of a greedy request changed with ASTRAL_DF2_C1K")
    if bad:
        print("\n".join(["INVALID: " + x for x in bad] + ["T54-FB verdict: INVALID"]))
        return 1
    print("\n".join(lines + ["FAIL: " + x for x in fails] + [f"T54-FB verdict: {'FAIL' if fails else 'PASS'}"]))
    return 1 if fails else 0


def main():
    c = json.loads(Path(sys.argv[2]).read_text())
    if sys.argv[1] == "plan":
        print("\n".join(plan(c)))
        return 0
    if sys.argv[1] == "sum":
        return summary(c, sys.argv[3])
    sys.exit(__doc__)


if __name__ == "__main__":
    sys.exit(main())

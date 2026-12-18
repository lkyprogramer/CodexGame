#!/usr/bin/env python3
"""T52 LPW07: the sealed test set (lpw_data3.py, lpw07_seal.json) behind lpw03_gen.py's engine runner and scorer.
usage: lpw07_gen.py goldcheck                         sandbox check of every code gold of the sealed set (no model involved)
       lpw07_gen.py gen ASTRAL MODEL OUT PASSES        lpw03_gen.py gen on the sealed set (LPW03_LIMIT / LPW03_LORA apply)
       lpw07_gen.py score OUT                          lpw03_gen.py score on the sealed set (controls stay on lpw_data2 train)

The set is built here, at run time, and its digest must equal the seal; nothing writes it to disk. lpw03_gen.problems
is replaced for the sealed calls only: the scorer controls of lpw03_gen.score ask for lpw_data2's train split and get it."""
import importlib.util
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
SEAL = json.loads((HERE / "lpw07_seal.json").read_text())["build"]["sha256"]


def mod(name):
    m = sys.modules.get(name)
    if m is None:
        spec = importlib.util.spec_from_file_location(name, HERE / f"{name}.py")
        m = importlib.util.module_from_spec(spec)
        sys.modules[name] = m
        spec.loader.exec_module(m)
    return m


G = mod("lpw03_gen")
ORIG = G.problems


def sealed(limit=None):
    """The sealed problems sorted by id, the first `limit` of each family (default LPW03_LIMIT, 0 = all), and the digest."""
    D3 = mod("lpw_data3")
    data = D3.build_all()
    got = D3.digest(data)
    if got != SEAL:
        sys.exit(f"sealed set {got} differs from lpw07_seal.json {SEAL}")
    limit = int(os.environ.get("LPW03_LIMIT", "0") or 0) if limit is None else limit
    out, seen = [], {}
    for p in sorted(data, key=lambda p: p["id"]):
        seen[p["family"]] = seen.get(p["family"], 0) + 1
        if not limit or seen[p["family"]] <= limit:
            out.append(p)
    return out, got


def problems(splits=None, limit=None):
    if splits == ("train",):
        return ORIG(splits, limit)
    return sealed(limit)


def goldcheck():
    D2 = mod("lpw_data2")
    probs = [p for p in sealed(0)[0] if p["family"] == "code"]
    bad, n = [], {"python": 0, "java": 0}
    for p in probs:
        a = p["answer"]
        n[a["lang"]] += 1
        if a["lang"] == "python":
            ok = D2.score(p, D2.gold_text(p)) == 1
        else:
            ops = [(o, tuple(q)) for o, q in a["ops"]]
            ok = bool(D2.run_java(D2.JAVA_HELPER + D2.java_src(ops, a["agg"]), a["tests"]))
        if not ok:
            bad.append(p["id"])
    py = next((p for p in probs if p["answer"]["lang"] == "python"), None)
    if py is not None and D2.score(py, "\x60\x60\x60python\ndef solve(a):\n    return 987654\n\x60\x60\x60") != 0:
        bad.append(py["id"] + " wrong solution accepted")
    print(f"goldcheck: {len(probs)} code golds (python {n['python']}, java {n['java']}), failing {len(bad)} {bad[:8]} -> {'PASS' if not bad else 'FAIL'}")
    return 0 if not bad else 1


def main():
    a = sys.argv[1:]
    if a == ["goldcheck"]:
        return goldcheck()
    G.problems = problems
    if a[:1] == ["gen"] and len(a) == 5:
        return G.gen(a[1], a[2], a[3], int(a[4]))
    if a[:1] == ["score"] and len(a) == 2:
        return G.score(a[1])
    sys.exit(__doc__)


if __name__ == "__main__":
    sys.exit(main())

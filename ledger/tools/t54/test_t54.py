"""Tests of the T54 helpers and summary (standard library only).

usage: python3 -I test_t54.py
"""
import copy
import gzip
import importlib.util
import json
import math
import random
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("t54_lib", HERE / "t54_lib.py")
lib = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lib)


class Lib(unittest.TestCase):
    def test_philox_known_answer(self):
        # Random123 known-answer vector for philox4x32-10, counter and key zero: first word.
        self.assertEqual(lib.philox(0, 0, 0, 0), 0x6627E8D5)

    def test_match_example(self):
        # The coupling example of 07: shared Gumbel 1/5 + 1/5 + 1/7, the maximal coupling 0.6.
        got = lib.shared_gumbel_match([0.6, 0.2, 0.2], [0.2, 0.6, 0.2], 0.0)
        self.assertAlmostEqual(got, 1 / 5 + 1 / 5 + 1 / 7, places=12)

    def test_match_identical_is_candidate_mass(self):
        p = [0.3, 0.2, 0.1]
        self.assertAlmostEqual(lib.shared_gumbel_match(p, [x / 0.6 for x in p], 0.4), 0.6, places=12)

    def test_match_deterministic_draft_is_p_of_draft(self):
        # A one-hot draft matches exactly when the target samples it.
        self.assertAlmostEqual(lib.shared_gumbel_match([0.5, 0.3, 0.1], [0.0, 1.0, 0.0], 0.1), 0.3, places=12)

    def test_match_monte_carlo(self):
        rng = random.Random(7)
        p = [0.35, 0.25, 0.15, 0.05]
        pout = 0.2
        q = [0.1, 0.5, 0.3, 0.1]
        want = lib.shared_gumbel_match(p, q, pout)
        n, hit = 200000, 0
        lp = [math.log(x) for x in p] + [math.log(pout)]
        lq = [math.log(x) for x in q]
        for _ in range(n):
            g = [-math.log(-math.log(rng.random() or 1e-300)) for _ in range(5)]
            t = max(range(5), key=lambda i: lp[i] + g[i])
            d = max(range(4), key=lambda i: lq[i] + g[i])
            hit += t == d
        sd = math.sqrt(want * (1 - want) / n)
        self.assertLess(abs(hit / n - want), 4 * sd)

    def test_min_overlap(self):
        self.assertAlmostEqual(lib.min_overlap([0.6, 0.2, 0.2], [0.2, 0.6, 0.2]), 0.6)

    def test_channels(self):
        gen = [200001, 200008, 5, 6, 200010, 200001, 200004, 7, 200010, 200006]
        self.assertEqual(lib.channels(gen), ["header", "header", "thinking", "thinking", "thinking", "header", "header", "final", "final", "header"])
        self.assertEqual(lib.channels([1, 2], raw=True), ["raw", "raw"])

    def test_selector_score_cap(self):
        s = lib.selector_score([[1.0, 2.0]], [0.5, 0.5], [1.0, 1.0], [40.0], 30.0)
        self.assertAlmostEqual(s[0], 30 * math.tanh(41.5 / 30))


def small_contract():
    c = json.loads((HERE / "t54_contract.json").read_text())
    c = copy.deepcopy(c)
    c["groups"]["chat"]["names"] = ["a0", "a1", "a2"]
    c["groups"]["tool"]["names"] = ["t0"]
    c["groups"]["long"]["names"] = ["l0"]
    c["settings"] = c["settings"][:2]
    c["generate_tokens"] = 60
    c["draft"]["k"] = 3
    c["numbers"]["min_rounds"] = 5
    c["numbers"]["min_groups"] = 4
    return c


def build(root, contract, kind="pass", rng=None):
    """A synthetic run that satisfies every structural check."""
    rng = rng or random.Random(1)
    k, n = contract["draft"]["k"], contract["generate_tokens"]
    cases, recs = [], {}
    (root / "gen").mkdir(parents=True)
    (root / "compact").mkdir()
    for fam in ("chat", "tool", "long"):
        for g in contract["groups"][fam]["names"]:
            for st in contract["settings"]:
                name, l0 = f"{g}_{st['id']}", 10
                gen = [rng.randrange(100, 140) for _ in range(n)]
                lend = l0 + n - k - 1
                (root / "gen" / f"{name}.txt").write_text("run 0: ...\nspec tokens: [" + ", ".join(map(str, gen)) + "]\n")
                cases.append({"name": name, "group": g, "family": fam, "setting": st["id"], "T": st["temperature"], "top_p": st["top_p"], "seed": contract["seed"],
                              "prompt_len": l0, "prompt_sha256": "x", "gen": gen, "stop": None, "lend": lend})
                pos, i = l0, 0
                while pos < lend:
                    cnt = rng.randint(1, k + 1)
                    path = gen[pos + 1 - l0:pos + 1 - l0 + k]
                    d = path[:cnt - 1] + [t + 1000 for t in path[cnt - 1:]]
                    tok = gen[pos + 1 - l0]
                    d1 = d[0]
                    others = [t for t in range(2000, 2016) if t != d1][:15]
                    cand = [d1] + others
                    if kind == "pass":
                        # target spread over 4 candidates, draft scores equal to log p: C1 = 0.25, C1K near 1.
                        p = [0.25, 0.25, 0.25, 0.24] + [0.0] * 12
                        score = [math.log(0.25) + 1e-6, math.log(0.25), math.log(0.25), math.log(0.24)] + [-30.0] * 12
                    else:
                        # the target can only take the draft among the candidates: noise can only lose.
                        p = [0.9] + [0.0] * 15
                        score = [10.0] + [0.0] * 15
                    rec = {"case": name, "pos": pos, "c": cnt, "tok": tok, "d": d, "am": d1, "cand": cand, "score": score, "p": p,
                           "pout": max(0.0, 1 - sum(p)), "pd": [p[0]] + [0.5] * (k - 1), "g": [rng.random() for _ in range(16)],
                           "sel": True, "selw": False, "s42": True, "s43": i % 2 == 0, "ch1": 0.5}
                    recs.setdefault(g, []).append(rec)
                    pos += cnt
                    i += 1
    (root / "cases.json").write_text(json.dumps({"cases": cases}))
    for g, rs in recs.items():
        with gzip.open(root / "compact" / f"{g}.jsonl.gz", "wt") as f:
            for r in rs:
                f.write(json.dumps(r) + "\n")
    (root / "contract.json").write_text(json.dumps(contract))
    return recs


def run_sum(root):
    p = subprocess.run([sys.executable, "-I", str(HERE / "t54_sum.py"), str(root), str(root / "contract.json")], capture_output=True, text=True)
    return p.returncode, p.stdout + p.stderr


def rewrite(root, g, fn):
    path = root / "compact" / f"{g}.jsonl.gz"
    with gzip.open(path, "rt") as f:
        rs = [json.loads(line) for line in f]
    rs = fn(rs)
    with gzip.open(path, "wt") as f:
        for r in rs:
            f.write(json.dumps(r) + "\n")


class Summary(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.c = small_contract()

    def tearDown(self):
        self.tmp.cleanup()

    def test_pass(self):
        build(self.root, self.c, "pass")
        rc, out = run_sum(self.root)
        self.assertEqual(rc, 0, out)
        self.assertIn("T54 verdict: PASS", out)

    def test_no_benefit(self):
        build(self.root, self.c, "flat")
        rc, out = run_sum(self.root)
        self.assertEqual(rc, 0, out)
        self.assertIn("T54 verdict: NO_BENEFIT", out)

    def test_missing_case(self):
        build(self.root, self.c)
        cs = json.loads((self.root / "cases.json").read_text())
        cs["cases"] = cs["cases"][1:]
        (self.root / "cases.json").write_text(json.dumps(cs))
        rc, out = run_sum(self.root)
        self.assertEqual(rc, 1, out)
        self.assertIn("INVALID", out)

    def test_repeated_round(self):
        build(self.root, self.c)
        rewrite(self.root, "a1", lambda rs: rs + rs[:1])
        rc, out = run_sum(self.root)
        self.assertEqual(rc, 1, out)
        self.assertIn("repeated round", out)

    def test_path_mismatch(self):
        build(self.root, self.c)

        def f(rs):
            rs[3]["tok"] += 1
            return rs
        rewrite(self.root, "a0", f)
        rc, out = run_sum(self.root)
        self.assertEqual(rc, 1, out)
        self.assertIn("does not follow the generated path", out)

    def test_dropped_rounds(self):
        build(self.root, self.c)
        rewrite(self.root, "t0", lambda rs: rs[:-1])
        rc, out = run_sum(self.root)
        self.assertEqual(rc, 1, out)
        self.assertIn("INVALID", out)

    def test_selector_replay_fails(self):
        build(self.root, self.c)

        def f(rs):
            for r in rs[:4]:
                r["sel"] = False
            return rs
        rewrite(self.root, "a2", f)
        rc, out = run_sum(self.root)
        self.assertEqual(rc, 1, out)
        self.assertIn("selector replay", out)

    def test_seed_control_fails(self):
        build(self.root, self.c)
        for g in ("a0", "a1", "a2", "t0", "l0"):
            def f(rs):
                for r in rs:
                    r["s43"] = True
                return rs
            rewrite(self.root, g, f)
        rc, out = run_sum(self.root)
        self.assertEqual(rc, 1, out)
        self.assertIn("negative sampler control", out)

    def test_wrong_predecessor_control_fails(self):
        build(self.root, self.c)
        for g in ("a0", "a1", "a2", "t0", "l0"):
            def f(rs):
                for r in rs:
                    r["selw"] = True
                return rs
            rewrite(self.root, g, f)
        rc, out = run_sum(self.root)
        self.assertEqual(rc, 1, out)
        self.assertIn("negative selector control", out)

    def test_generation_file_changed(self):
        build(self.root, self.c)
        p = self.root / "gen" / "l0_s2.txt"
        p.write_text(p.read_text().replace("spec tokens: [1", "spec tokens: [9", 1) if "spec tokens: [1" in p.read_text() else "spec tokens: [1]\n")
        rc, out = run_sum(self.root)
        self.assertEqual(rc, 1, out)
        self.assertIn("do not match", out)

    def test_too_few_groups(self):
        build(self.root, self.c)
        for g in ("a0", "a1"):
            rewrite(self.root, g, lambda rs: [])
        rc, out = run_sum(self.root)
        self.assertEqual(rc, 1, out)
        self.assertIn("INVALID", out)


if __name__ == "__main__":
    unittest.main()

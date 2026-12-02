"""Tests of the T55 W summary (standard library only). usage: python3 -I test_t55w.py"""
import importlib.util
import json
import random
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent


def load(name):
    spec = importlib.util.spec_from_file_location(name, HERE / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


sm, pl = load("t55w_sum"), load("t55w_plan")
CONTRACT = json.loads((HERE / "t55w_contract.json").read_text())
COST = {k: 10.0 + k for k in range(1, 8)}


class Sims(unittest.TestCase):
    def test_oracle(self):
        rs = [{"acc": 0}, {"acc": 3}]
        self.assertEqual(sm.sim_oracle(rs, COST, 9.0), (1 + 4, 9.0 + 13.0))

    def test_fixed(self):
        rs = [{"acc": 0}, {"acc": 5}]
        self.assertEqual(sm.sim_fixed(rs, COST, 2), (1 + 3, 24.0))

    def test_chance_window(self):
        rs = [{"acc": 7, "chance": [0.9, 0.9, 0.9, 0.2, 0.9, 0.9, 0.9]}, {"acc": 2, "chance": [0.1] * 7}]
        tok, ms = sm.sim_chance(rs, COST, 9.0, 0.5)
        # first: products 0.9, 0.81, 0.729, 0.146 -> L = 3, 4 tokens at c(3); second: plain step
        self.assertEqual((tok, ms), (4 + 1, 13.0 + 9.0))

    def test_depth_probes_after_plain(self):
        rs = [{"acc": 7}] * 20
        tok, ms = sm.sim_depth(rs, {k: 100.0 for k in range(1, 8)}, 1.0, 0.9)
        # costly rounds: plain steps, a probe after 8 of them
        self.assertGreater(tok, 20)

    def test_crossfit_uses_other_fold(self):
        per = [[{"acc": 1}], [{"acc": 1}]]
        calls = []

        def sim(rs, q):
            calls.append(q)
            return (q, 1.0)
        v, chosen = sm.crossfit(per, [1, 2], sim)
        self.assertEqual(chosen, {0: 2, 1: 2})

    def test_plan_size(self):
        rows = pl.plan(CONTRACT)
        names = [r[0] for r in rows]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(sum(r[1] == "cost" for r in rows), 7 * 8)
        self.assertEqual(sum(r[8] == 1 for r in rows), 5)


def build(root, rng):
    rows = pl.plan(CONTRACT)
    (root / "out").mkdir(parents=True)
    (root / "log").mkdir()
    (root / "plan.tsv").write_text("".join("\t".join(map(str, r)) + "\n" for r in rows))
    for name, phase, b, i, d, k, pol, n, chk, ch in rows:
        lines = []
        for j in range(40):
            kk = k if pol == "fixed" else rng.randint(2, k)
            a = rng.randint(0, kk)
            o = {"pos": j, "k": kk, "acc": a, "ms": COST[kk] + rng.random()}
            if ch:
                o["chance"] = [0.95 if t < a else 0.2 for t in range(7)]
            lines.append(json.dumps(o))
        (root / "log" / f"{name}.jsonl").write_text("\n".join(lines) + "\n")
        (root / "out" / f"{name}.rc").write_text("0\n")
        text = "run 0: ...\n"
        if chk:
            text += f"plain decode {n - 1} tok at 100.0 tok/s; spec output equals plain greedy for the first {n} / {n} tokens\n"
        (root / "out" / f"{name}.txt").write_text(text)
    (root / "contract.json").write_text(json.dumps(CONTRACT))


def run_sum(root):
    p = subprocess.run([sys.executable, "-I", str(HERE / "t55w_sum.py"), str(root), str(root / "contract.json")], capture_output=True, text=True)
    return p.returncode, p.stdout + p.stderr


class Summary(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        build(self.root, random.Random(2))

    def tearDown(self):
        self.tmp.cleanup()

    def test_valid(self):
        rc, out = run_sum(self.root)
        self.assertEqual(rc, 0, out)
        self.assertIn("T55 W: VALID", out)
        self.assertIn("policy chance:", out)
        self.assertIn("prune dynamic k in 200k df2", out)

    def test_missing_run(self):
        (self.root / "log" / "acc_64k_1_dsp_k7.jsonl").unlink()
        rc, out = run_sum(self.root)
        self.assertEqual(rc, 1, out)

    def test_fixed_log_with_other_k(self):
        p = self.root / "log" / "cost_32k_0_df2_k3.jsonl"
        p.write_text(p.read_text().replace('"k": 3', '"k": 4', 1))
        rc, out = run_sum(self.root)
        self.assertEqual(rc, 1, out)
        self.assertIn("other k", out)

    def test_bad_chance(self):
        p = self.root / "log" / "acc_short_1_df2_k7.jsonl"
        p.write_text(p.read_text().replace("0.95", "1.5", 1))
        rc, out = run_sum(self.root)
        self.assertEqual(rc, 1, out)
        self.assertIn("chances", out)

    def test_check_failed(self):
        p = self.root / "out" / "acc_128k_0_df2_k7.txt"
        p.write_text(p.read_text().replace("first 512 / 512", "first 300 / 512"))
        rc, out = run_sum(self.root)
        self.assertEqual(rc, 1, out)
        self.assertIn("spec == plain", out)

    def test_failed_rc(self):
        (self.root / "out" / "burst_200k_1_df2_k7.rc").write_text("1\n")
        rc, out = run_sum(self.root)
        self.assertEqual(rc, 1, out)


if __name__ == "__main__":
    unittest.main()

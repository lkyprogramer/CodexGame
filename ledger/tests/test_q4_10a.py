"""Q4-10a comparator (tools/q4/q4_10a_cmp.py): verdicts on synthetic dumps, including a fault local to one token
that the aggregate gate cannot see. Needs numpy (the 4090's venv); skipped without it."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

try:
    import numpy as np
except ImportError:  # the control machine has no numpy
    np = None

CMP = Path(__file__).resolve().parents[1] / "tools" / "q4" / "q4_10a_cmp.py"
ROW, N, LAYERS, ARMS, KB = 16, 1024, (3, 39), (1, 171), 8


def kept_bytes(sets):
    out = []
    for s in sets:
        out.append(len(s))
        out.extend(sorted(s))
    return np.array(out, dtype="<u4").tobytes()


@unittest.skipIf(np is None, "numpy not installed")
class Q410a(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name)
        rng = np.random.default_rng(7)
        self.inp = {l: rng.standard_normal((N, ROW)).astype("<f4") for l in LAYERS}
        self.out = {l: (self.inp[l] + rng.standard_normal((N, ROW))).astype("<f4") for l in LAYERS}
        # a legal, active selection (KB = 8 blocks at most): once more are visible, blocks 0 .. 6 and the newest
        self.kept = [set(range((p + 1) // 4)) if (p + 1) // 4 <= KB else set(range(KB - 1)) | {(p + 1) // 4 - 1} for p in range(N)]

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, t, out=None, kept=None, skip=()):
        for l in LAYERS:
            if l in skip:
                continue
            self.inp[l].tofile(self.d / ("t%d.L%d.in.f32" % (t, l)))
            (out or self.out)[l].tofile(self.d / ("t%d.L%d.out.f32" % (t, l)))
            (self.d / ("t%d.L%d.kept.u32" % (t, l))).write_bytes(kept_bytes(kept or self.kept))

    def run_cmp(self):
        env = dict(os.environ, Q4_10A_ROW=str(ROW), Q4_10A_KB=str(KB))
        r = subprocess.run([sys.executable, "-I", str(CMP), str(self.d), "3,39", "128", ",".join(map(str, ARMS))],
                           capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads((self.d / "cmp.json").read_text())

    def test_identical_and_noisy_arms_pass(self):
        self.write(128)
        self.write(1)
        noisy = {l: (self.out[l] + 1e-6 * np.ones_like(self.out[l])).astype("<f4") for l in LAYERS}
        self.write(171, out=noisy)
        r = self.run_cmp()
        self.assertEqual(r["verdict"], "PASS", r)
        self.assertTrue(r["arms"]["t1.L3"]["bitwise_out"])
        self.assertGreater(r["arms"]["t171.L39"]["delta_rel"], 0)

    def test_fault_at_one_token_fails_g3_only(self):
        self.write(128)
        self.write(1)
        bad = {l: self.out[l].copy() for l in LAYERS}
        # token 50 loses a fifth of its update: about 0.2 / sqrt(1024) in aggregate, 0.2 at the token
        bad[39][50] = self.out[39][50] - 0.2 * (self.out[39][50] - self.inp[39][50])
        self.write(171, out=bad)
        r = self.run_cmp()
        a = r["arms"]["t171.L39"]
        self.assertEqual(r["verdict"], "FAIL")
        self.assertTrue(a["g2"], a)
        self.assertFalse(a["g3"], a)
        self.assertEqual(a["e_argmax"], 50)

    def test_kept_differences_fail(self):
        self.write(128)
        self.write(1)
        k = [set(s) for s in self.kept]
        k[45] = (k[45] - {10}) | {9}  # one swap (token 45 keeps 0 .. 6 and 10 of blocks 0 .. 10): allowed
        self.write(171, kept=k)
        r = self.run_cmp()
        self.assertEqual(r["verdict"], "PASS", r)
        self.assertEqual(r["arms"]["t171.L3"]["first_diff_positions"], [45])
        k[46] = (k[46] - {1, 2}) | {7, 8}  # two swaps at one token: a symmetric difference of 4
        self.write(171, kept=k)
        r = self.run_cmp()
        self.assertEqual(r["verdict"], "FAIL")
        self.assertFalse(r["arms"]["t171.L3"]["g4"])
        k[46] = set(self.kept[46])
        for p in range(171, 171 + 6):  # 6 differing tokens at a launch edge of 171: 0.6% of 1,024 tokens
            k[p] = (k[p] - {0}) | {7}
        self.write(171, kept=k)
        r = self.run_cmp()
        self.assertEqual(r["verdict"], "FAIL")
        self.assertEqual(r["arms"]["t171.L3"]["launch_edge_diff_tokens"], 4)

    def test_nan_fails_and_missing_arm_is_incomplete(self):
        self.write(128)
        self.write(1, skip=(39,))
        nan = {l: self.out[l].copy() for l in LAYERS}
        nan[3][5, 0] = np.nan
        self.write(171, out=nan)
        r = self.run_cmp()
        self.assertEqual(r["verdict"], "FAIL")
        self.assertFalse(r["arms"]["t171.L3"]["g0"]["pass"])
        self.assertIsNone(r["arms"]["t1.L39"]["pass"])
        (self.d / "t171.L3.out.f32").unlink()
        self.out[3].tofile(self.d / "t171.L3.out.f32")
        self.assertEqual(self.run_cmp()["verdict"], "INCOMPLETE")


    def test_missing_base_kept_is_incomplete(self):
        # counterexample 1 (v3.0.193): without the base's kept file G4 used to be skipped and the verdict was PASS
        self.write(128)
        self.write(1)
        self.write(171)
        (self.d / "t128.L3.kept.u32").unlink()
        r = self.run_cmp()
        self.assertEqual(r["verdict"], "INCOMPLETE", r)
        self.assertIsNone(r["arms"]["t1.L3"]["g4"])
        self.assertTrue(r["arms"]["t1.L39"]["g4"])
        self.assertEqual(r["rows_passed"], 2)

    def test_all_zero_counts_fail(self):
        # counterexample 2 (v3.0.193): every kept count 0 in every run used to pass G4 (same sets, "active")
        zero = [set() for _ in range(N)]
        for t in (128,) + ARMS:
            self.write(t, kept=zero)
        r = self.run_cmp()
        self.assertEqual(r["verdict"], "FAIL", r)
        self.assertEqual(r["arms"]["base.L3.kept"]["state"], "illegal")
        self.assertFalse(r["arms"]["t171.L39"]["g4"])

    def test_illegal_or_missing_arm_kept(self):
        self.write(128)
        self.write(1)
        k = [set(s) for s in self.kept]
        k[300] = k[300] | {(300 + 1) // 4}  # a block that is not complete yet, and one too many
        self.write(171, kept=k)
        r = self.run_cmp()
        self.assertEqual(r["verdict"], "FAIL", r)
        self.assertFalse(r["arms"]["t171.L3"]["g4"])
        self.write(171)
        (self.d / "t171.L39.kept.u32").unlink()
        r = self.run_cmp()
        self.assertEqual(r["verdict"], "INCOMPLETE", r)
        self.assertIsNone(r["arms"]["t171.L39"]["g4"])


if __name__ == "__main__":
    unittest.main()

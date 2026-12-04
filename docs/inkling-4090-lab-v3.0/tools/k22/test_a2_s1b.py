#!/usr/bin/env python3
"""CPU tests for a2_s1b_sum.py on synthetic a2_s1b.sh run directories. usage: python3 -IB test_a2_s1b.py"""
import contextlib
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location("a2_s1b_sum", Path(__file__).resolve().parent / "a2_s1b_sum.py")
S = importlib.util.module_from_spec(spec)
spec.loader.exec_module(S)
L = "K22-A step 2a step 1b verdict: "


def make(d, kl=(0.003, 0.003, 0.003), b=0, c=0, drop=None, rc_bad=None, short=None):
    """Every window: KL constant per pair; in the first window of each length, positions 0..b-1 flip only for i8 and
    b..b+c-1 only for kv8."""
    o = Path(d)
    rc = []
    first = True
    for Ln, ws in S.WINDOWS.items():
        for w in ws:
            t = f"{Ln}-{w}"
            for s in S.STEPS:
                rc.append(f"{t} {s} rc={1 if rc_bad == (t, s) else 0}")
            if drop == t:
                continue
            n = S.N - 1 if short == t else S.N
            agree = [[1] * n, [1] * n, [1] * n]
            if first:
                for i in range(b):
                    agree[1][i] = 0
                for i in range(b, b + c):
                    agree[0][i] = 0
            first = False
            (o / f"pos{t}.json").write_text(json.dumps({"pos": list(range(n)), "ref_margin": [1.0] * n,
                                                         "kl": [[kl[i]] * n for i in range(3)], "agree": agree}))
        first = True
    (o / "rc.txt").write_text("\n".join(rc) + "\n")
    return o


class Verdict(unittest.TestCase):
    def v(self, **kw):
        with tempfile.TemporaryDirectory() as d:
            o = make(d, **kw)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = S.verdict(o)
            return rc, buf.getvalue().strip().splitlines()[-1]

    def test_pass(self):
        self.assertEqual(self.v(), (0, L + "PASS"))
        self.assertEqual(self.v(b=1), (0, L + "PASS"))              # one extra flip is within max(1, 2 sqrt(1))
        self.assertEqual(self.v(b=6, c=3), (0, L + "PASS"))         # 3 <= 2 sqrt(9) = 6

    def test_fail_flips(self):
        self.assertEqual(self.v(b=5), (1, L + "FAIL"))              # 5 > 2 sqrt(5) = 4.47

    def test_fail_kl(self):
        self.assertEqual(self.v(kl=(0.003, 0.0038, 0.003)), (1, L + "FAIL"))   # mean > 1.25 x kv8
        self.assertEqual(self.v(kl=(0.004, 0.0045, 0.002)), (1, L + "FAIL"))   # mean > 2 x noise

    def test_invalid(self):
        self.assertEqual(self.v(drop="8192-38000"), (1, L + "INVALID"))
        self.assertEqual(self.v(rc_bad=("130944-30000", "kv8h")), (1, L + "INVALID"))
        self.assertEqual(self.v(short="130944-179000"), (1, L + "INVALID"))

    def test_windows_fresh(self):
        # none of the windows is step 1's document (offset 0) and every window fits the 310,761-token corpus
        for Ln, ws in S.WINDOWS.items():
            self.assertNotIn(0, ws)
            self.assertTrue(all(w + Ln <= 310761 for w in ws))


if __name__ == "__main__":
    unittest.main(verbosity=1)

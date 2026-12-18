#!/usr/bin/env python3
"""CPU tests for k22ge_sum.py (synthetic run directories from test_k22b.py). usage: python3 -IB test_k22ge.py"""
import contextlib
import importlib.util
import io
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent


def load(name):
    spec = importlib.util.spec_from_file_location(name, HERE / f"{name}.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


S = load("k22ge_sum")
T = load("test_k22b")


class Verdict(unittest.TestCase):
    def v(self, cases=112, **kw):
        with tempfile.TemporaryDirectory() as d:
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = S.verdict(T.make(d, cases=cases, **kw))
            return rc, buf.getvalue().strip().splitlines()[-1]

    def test_keep(self):
        self.assertEqual(self.v(cand=(0.32, 5.10, 25.9)), (0, "K22-G+E merge verdict: KEEP"))
        self.assertEqual(self.v(cand=(0.330, 5.41, 26.3)), (0, "K22-G+E merge verdict: KEEP"))   # medians equal to the base

    def test_no_benefit(self):
        self.assertEqual(self.v(cand=(0.340, 5.10, 25.9))[1], "K22-G+E merge verdict: NO_BENEFIT")   # 2048 slower
        self.assertEqual(self.v(cand=(0.32, 5.50, 25.9))[1], "K22-G+E merge verdict: NO_BENEFIT")    # 32768 slower
        self.assertEqual(self.v(cand=(0.32, 5.10, 27.5))[1], "K22-G+E merge verdict: NO_BENEFIT")    # 130944 slower

    def test_fail_and_invalid(self):
        self.assertEqual(self.v(differ=1), (1, "K22-G+E merge verdict: FAIL"))
        self.assertEqual(self.v(cases=110, cand=(0.32, 5.10, 25.9)), (1, "K22-G+E merge verdict: FAIL"))
        self.assertEqual(self.v(drop=True), (1, "K22-G+E merge verdict: INVALID"))


if __name__ == "__main__":
    unittest.main(verbosity=1)

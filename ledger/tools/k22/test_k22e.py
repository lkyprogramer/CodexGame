#!/usr/bin/env python3
"""CPU tests for k22e_sum.py (synthetic run directories from test_k22b.py). usage: python3 -IB test_k22e.py"""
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


S = load("k22e_sum")
T = load("test_k22b")


class Verdict(unittest.TestCase):
    def v(self, cases=112, **kw):
        with tempfile.TemporaryDirectory() as d:
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = S.verdict(T.make(d, cases=cases, **kw))
            return rc, buf.getvalue().strip().splitlines()[-1]

    def test_keep(self):
        self.assertEqual(self.v(cand=(0.322, 5.30, 26.3)), (0, "K22-E verdict: KEEP"))   # medians: 2048 -2.4%, 32768 -2.0%

    def test_no_benefit(self):
        self.assertEqual(self.v(cand=(0.328, 5.30, 26.3))[1], "K22-E verdict: NO_BENEFIT")   # 2048 -0.6%
        self.assertEqual(self.v(cand=(0.320, 5.34, 26.3))[1], "K22-E verdict: NO_BENEFIT")   # 32768 -1.3%
        self.assertEqual(self.v(cand=(0.320, 5.25, 26.6))[1], "K22-E verdict: NO_BENEFIT")   # 130944 slower

    def test_fail_and_invalid(self):
        self.assertEqual(self.v(differ=1), (1, "K22-E verdict: FAIL"))
        self.assertEqual(self.v(cases=110, cand=(0.322, 5.30, 26.3)), (1, "K22-E verdict: FAIL"))   # the two new cases missing
        self.assertEqual(self.v(drop=True), (1, "K22-E verdict: INVALID"))


if __name__ == "__main__":
    unittest.main(verbosity=1)

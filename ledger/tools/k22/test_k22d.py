#!/usr/bin/env python3
"""CPU tests for k22d_sum.py (synthetic run directories from test_k22b.py). usage: python3 -IB test_k22d.py"""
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


D = load("k22d_sum")
T = load("test_k22b")


class Verdict(unittest.TestCase):
    def v(self, **kw):
        with tempfile.TemporaryDirectory() as d:
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = D.verdict(T.make(d, **kw))
            return rc, buf.getvalue().strip().splitlines()[-1]

    def test_keep(self):
        self.assertEqual(self.v(cand=(0.322, 5.25, 26.3)), (0, "K22-D verdict: KEEP"))   # 2048 -2.4%, 32768 -3.0%

    def test_no_benefit(self):
        self.assertEqual(self.v(cand=(0.325, 5.25, 26.3))[1], "K22-D verdict: NO_BENEFIT")   # 2048 -1.5%
        self.assertEqual(self.v(cand=(0.320, 5.32, 26.3))[1], "K22-D verdict: NO_BENEFIT")   # 32768 -1.7%
        self.assertEqual(self.v(cand=(0.320, 5.25, 26.6))[1], "K22-D verdict: NO_BENEFIT")   # 130944 slower

    def test_fail_and_invalid(self):
        self.assertEqual(self.v(differ=1), (1, "K22-D verdict: FAIL"))
        self.assertEqual(self.v(drop=True), (1, "K22-D verdict: INVALID"))


if __name__ == "__main__":
    unittest.main(verbosity=1)

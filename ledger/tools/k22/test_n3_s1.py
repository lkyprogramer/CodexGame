#!/usr/bin/env python3
"""CPU tests for n3_s1_sum.py (synthetic run directories from test_n2_s1.py). usage: python3 -IB test_n3_s1.py"""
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


S = load("n3_s1_sum")
T = load("test_n2_s1")   # make(): base (0.300, 4.900, 24.500)


class Verdict(unittest.TestCase):
    def v(self, cases=112, f16acc=0, **kw):
        with tempfile.TemporaryDirectory() as d:
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = S.verdict(T.make(d, cases=cases, f16acc=f16acc, **kw))
            return rc, buf.getvalue().strip().splitlines()[-1]

    def test_keep(self):
        self.assertEqual(self.v(h=(0.300, 4.790, 23.950)), (0, "K22-N3 step 1 verdict: KEEP"))   # -2.2% at both

    def test_no_benefit(self):
        self.assertEqual(self.v(h=(0.300, 4.830, 23.950))[1], "K22-N3 step 1 verdict: NO_BENEFIT")   # 32768 -1.4%
        self.assertEqual(self.v(h=(0.300, 4.790, 24.150))[1], "K22-N3 step 1 verdict: NO_BENEFIT")   # 130944 -1.4%
        self.assertEqual(self.v(h=(0.310, 4.790, 23.950))[1], "K22-N3 step 1 verdict: NO_BENEFIT")   # 2048 slower

    def test_fail_and_invalid(self):
        self.assertEqual(self.v(differ=1), (1, "K22-N3 step 1 verdict: FAIL"))
        self.assertEqual(self.v(cases=114, f16acc=2), (1, "K22-N3 step 1 verdict: FAIL"))   # not the 112-case selftest
        self.assertEqual(self.v(t45=False), (1, "K22-N3 step 1 verdict: FAIL"))
        self.assertEqual(self.v(drop=True), (1, "K22-N3 step 1 verdict: INVALID"))


if __name__ == "__main__":
    unittest.main(verbosity=1)

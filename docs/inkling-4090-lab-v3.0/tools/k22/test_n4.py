#!/usr/bin/env python3
"""CPU tests for n4_s1_sum.py, on test_n3l.py's synthetic run directories. usage: python3 -IB test_n4.py"""
import contextlib
import importlib.util
import io
import tempfile
import unittest
from pathlib import Path


def load(name):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).resolve().parent / f"{name}.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


S, T = load("n4_s1_sum"), load("test_n3l")


class Verdict(unittest.TestCase):
    def v(self, **kw):
        with tempfile.TemporaryDirectory() as d:
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = S.verdict(T.make(d, **kw))
            return rc, buf.getvalue().strip().splitlines()[-1]

    def test_keep(self):
        self.assertEqual(self.v(), (0, "K22-N4 step 1 verdict: KEEP"))

    def test_no_benefit(self):
        self.assertEqual(self.v(h=(0.270, 4.410, 22.000, 49.000))[1], "K22-N4 step 1 verdict: NO_BENEFIT")
        self.assertEqual(self.v(h=(0.270, 4.500, 21.500, 49.000))[1], "K22-N4 step 1 verdict: NO_BENEFIT")   # 32768 slower

    def test_fail(self):
        self.assertEqual(self.v(f16h=1), (1, "K22-N4 step 1 verdict: FAIL"))
        self.assertEqual(self.v(differ=1), (1, "K22-N4 step 1 verdict: FAIL"))
        self.assertEqual(self.v(kv8h=((0.0040, 0.040, 0), (0.0064, 0.045, 0))), (1, "K22-N4 step 1 verdict: FAIL"))

    def test_invalid(self):
        self.assertEqual(self.v(drop=True), (1, "K22-N4 step 1 verdict: INVALID"))


if __name__ == "__main__":
    unittest.main(verbosity=1)

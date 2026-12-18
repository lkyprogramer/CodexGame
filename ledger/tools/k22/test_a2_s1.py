#!/usr/bin/env python3
"""CPU tests for a2_s1_sum.py, on test_n3l.py's synthetic run directories (selftest 117 / 117 with 2 f16acc cases, as on
23b9c11). usage: python3 -IB test_a2_s1.py"""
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


S, T = load("a2_s1_sum"), load("test_n3l")
L = "K22-A step 2a step 1 verdict: "


class Verdict(unittest.TestCase):
    def v(self, f16acc=2, **kw):
        kw.setdefault("cases", 117)
        with tempfile.TemporaryDirectory() as d:
            o = T.make(d, **kw)
            c = Path(o) / "checks.txt"
            c.write_text(c.read_text().replace("f16acc cases 0", f"f16acc cases {f16acc}"))
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = S.verdict(o)
            return rc, buf.getvalue().strip().splitlines()[-1]

    def test_keep(self):
        self.assertEqual(self.v(), (0, L + "KEEP"))

    def test_no_benefit(self):
        self.assertEqual(self.v(h=(0.270, 4.410, 22.000, 49.000))[1], L + "NO_BENEFIT")

    def test_fail(self):
        self.assertEqual(self.v(f16h=1), (1, L + "FAIL"))
        self.assertEqual(self.v(differ=1), (1, L + "FAIL"))
        self.assertEqual(self.v(kv8h=((0.0040, 0.040, 0), (0.0064, 0.045, 0))), (1, L + "FAIL"))
        self.assertEqual(self.v(cases=115), (1, L + "FAIL"))     # the 1c8787f selftest count is not this base's
        self.assertEqual(self.v(f16acc=0), (1, L + "FAIL"))

    def test_invalid(self):
        self.assertEqual(self.v(drop=True), (1, L + "INVALID"))


if __name__ == "__main__":
    unittest.main(verbosity=1)

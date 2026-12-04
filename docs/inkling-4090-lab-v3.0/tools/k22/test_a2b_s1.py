#!/usr/bin/env python3
"""CPU tests for a2b_s1_sum.py: test_n3l.py's synthetic run directories (selftest 117 / 117 with 2 f16acc cases) with
test_a2_s1b.py's synthetic KL windows in kl1b/. usage: python3 -IB test_a2b_s1.py"""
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


S, T, B = load("a2b_s1_sum"), load("test_n3l"), load("test_a2_s1b")
L = "K22-A step 2b step 1 verdict: "


class Verdict(unittest.TestCase):
    def v(self, f16acc=2, kl=None, nokl=False, **kw):
        kw.setdefault("cases", 117)
        with tempfile.TemporaryDirectory() as d:
            o = T.make(d, **kw)
            c = Path(o) / "checks.txt"
            c.write_text(c.read_text().replace("f16acc cases 0", f"f16acc cases {f16acc}"))
            k = Path(o) / "kl1b"
            k.mkdir()
            if not nokl:
                B.make(k, **(kl or {}))
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = S.verdict(o)
            return rc, buf.getvalue().strip().splitlines()[-1]

    def test_keep(self):
        self.assertEqual(self.v(), (0, L + "KEEP"))

    def test_no_benefit(self):
        self.assertEqual(self.v(h=(0.270, 4.410, 22.000, 49.000)), (0, L + "NO_BENEFIT"))

    def test_fail_part1(self):
        self.assertEqual(self.v(f16h=1), (1, L + "FAIL"))         # the f8 mode touches f16 K/V
        self.assertEqual(self.v(differ=1), (1, L + "FAIL"))       # the default path changed
        self.assertEqual(self.v(cases=115), (1, L + "FAIL"))
        self.assertEqual(self.v(f16acc=0), (1, L + "FAIL"))

    def test_fail_kl(self):
        self.assertEqual(self.v(kl={"b": 5}), (1, L + "FAIL"))                        # paired flips
        self.assertEqual(self.v(kl={"kl": (0.003, 0.0038, 0.003)}), (1, L + "FAIL"))  # mean > 1.25 x main's kv8
        self.assertEqual(self.v(kl={"kl": (0.003, 0.0038, 0.003)}, h=(0.270, 4.410, 22.000, 49.000)), (1, L + "FAIL"))

    def test_single_window_kl_not_needed(self):
        # part 1 ignores the kl.txt rows of a2_s1.sh's single-window check; only "kl rc=0" matters
        self.assertEqual(self.v(kv8h=((0.0040, 0.040, 9), (0.0099, 0.099, 9))), (0, L + "KEEP"))

    def test_invalid(self):
        self.assertEqual(self.v(drop=True), (1, L + "INVALID"))
        self.assertEqual(self.v(nokl=True), (1, L + "INVALID"))
        self.assertEqual(self.v(kl={"drop": "130944-100000"}), (1, L + "INVALID"))


if __name__ == "__main__":
    unittest.main(verbosity=1)

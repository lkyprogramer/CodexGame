#!/usr/bin/env python3
"""CPU tests for a2_flip_sum.py on synthetic run directories. usage: python3 -IB test_a2_flip.py"""
import contextlib
import importlib.util
import io
import tempfile
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location("a2_flip_sum", Path(__file__).resolve().parent / "a2_flip_sum.py")
S = importlib.util.module_from_spec(spec)
spec.loader.exec_module(S)


def make(d, differ=(0, 0), cases=117, f16acc=2, t45=True, drop=False):
    o = Path(d)
    lines = []
    for mode, n in (("f16", 4), ("kv8", 3)):
        lines += [f"{mode} {a} rc=0" for a in ("base", "hold", "flip", "flip0")]
        lines.append(f"ident {mode} default: {n} files, {differ[0] if mode == 'f16' else 0} differ")
        if not (drop and mode == "kv8"):
            lines.append(f"ident {mode} optout: {n} files, {differ[1] if mode == 'kv8' else 0} differ")
    (o / "ident.txt").write_text("\n".join(lines) + "\n")
    (o / "checks.txt").write_text(f"selftest rc=0 {cases} / {cases} cases passed\nf16acc cases {f16acc}\n" + ("t45 rc=0\n" if t45 else "t45 rc=1\n"))
    return str(o)


class Verdict(unittest.TestCase):
    def v(self, **kw):
        with tempfile.TemporaryDirectory() as d:
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = S.verdict(make(d, **kw))
            return rc, buf.getvalue().strip().splitlines()[-1]

    def test_pass(self):
        self.assertEqual(self.v(), (0, "K22-A 2a default switch verdict: PASS"))

    def test_fail(self):
        self.assertEqual(self.v(differ=(1, 0)), (1, "K22-A 2a default switch verdict: FAIL"))   # default differs from the G2 arm
        self.assertEqual(self.v(differ=(0, 2)), (1, "K22-A 2a default switch verdict: FAIL"))   # opt-out is not the old path
        self.assertEqual(self.v(cases=115)[1], "K22-A 2a default switch verdict: FAIL")
        self.assertEqual(self.v(f16acc=0)[1], "K22-A 2a default switch verdict: FAIL")
        self.assertEqual(self.v(t45=False)[1], "K22-A 2a default switch verdict: FAIL")

    def test_invalid(self):
        self.assertEqual(self.v(drop=True), (1, "K22-A 2a default switch verdict: INVALID"))


if __name__ == "__main__":
    unittest.main(verbosity=1)

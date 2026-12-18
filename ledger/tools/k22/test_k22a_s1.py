#!/usr/bin/env python3
"""CPU tests for k22a_s1_sum.py on synthetic run directories. usage: python3 -IB test_k22a_s1.py"""
import importlib.util
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("k22a_s1_sum", HERE / "k22a_s1_sum.py")
S = importlib.util.module_from_spec(spec)
spec.loader.exec_module(S)


def make(d, base=(5.5, 29.4, 55.0), cand=(5.5, 27.6, 52.0), differ=0, tok_c="aa", selftest=True, drop=False):
    o = Path(d)
    (o / "ident.txt").write_text(f"f16 base rc=0\nf16 cand rc=0\nident f16: 4 files, 0 differ\nkv8 base rc=0\nkv8 cand rc=0\nident kv8: 3 files, {differ} differ\n")
    (o / "checks.txt").write_text(("selftest rc=0 110 / 110 cases passed\n" if selftest else "selftest rc=1 x\n") + "t45 rc=0\n")
    lines = []
    for i in (1, 2, 3):
        for L, b, c in zip((32768, 130944, 200704), base, cand):
            lines.append(f"{i} base {L} rc=0 prompt {L} tok in {b + 0.01 * i:.3f} s tok=aa")
            if not (drop and i == 3 and L == 130944):
                lines.append(f"{i} cand {L} rc=0 prompt {L} tok in {c + 0.01 * i:.3f} s tok={tok_c}")
    (o / "time.txt").write_text("\n".join(lines) + "\n")
    return str(o)


class Verdict(unittest.TestCase):
    def v(self, **kw):
        with tempfile.TemporaryDirectory() as d:
            import io, contextlib
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = S.verdict(make(d, **kw))
            return rc, buf.getvalue().strip().splitlines()[-1]

    def test_keep(self):
        self.assertEqual(self.v(), (0, "K22-A step 1 verdict: KEEP"))

    def test_no_benefit_small_gain_or_long_regression(self):
        self.assertEqual(self.v(cand=(5.5, 28.5, 52.0))[1], "K22-A step 1 verdict: NO_BENEFIT")
        self.assertEqual(self.v(cand=(5.5, 27.0, 56.0))[1], "K22-A step 1 verdict: NO_BENEFIT")

    def test_fail_and_invalid(self):
        self.assertEqual(self.v(differ=1), (1, "K22-A step 1 verdict: FAIL"))
        self.assertEqual(self.v(tok_c="bb"), (1, "K22-A step 1 verdict: FAIL"))
        self.assertEqual(self.v(selftest=False), (1, "K22-A step 1 verdict: FAIL"))
        self.assertEqual(self.v(drop=True), (1, "K22-A step 1 verdict: INVALID"))


if __name__ == "__main__":
    unittest.main(verbosity=1)

#!/usr/bin/env python3
"""CPU tests for k22b_sum.py on synthetic run directories. usage: python3 -IB test_k22b.py"""
import contextlib
import importlib.util
import io
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("k22b_sum", HERE / "k22b_sum.py")
S = importlib.util.module_from_spec(spec)
spec.loader.exec_module(S)


def make(d, base=(0.330, 5.41, 26.3), cand=(0.300, 5.20, 25.9), differ=0, tok_c="aa", t45=True, drop=False, cases=110):
    o = Path(d)
    (o / "ident.txt").write_text(f"f16 base rc=0\nf16 cand rc=0\nident f16: 4 files, {differ} differ\nkv8 base rc=0\nkv8 cand rc=0\nident kv8: 3 files, 0 differ\n")
    (o / "checks.txt").write_text(f"selftest rc=0 {cases} / {cases} cases passed\n" + ("t45 rc=0\n" if t45 else "t45 rc=1\n"))
    lines = []
    for i in range(1, 6):
        for L, b, c in zip((2048, 32768, 130944), base, cand):
            lines.append(f"{i} base {L} rc=0 prompt {L} tok in {b + 0.001 * i:.3f} s tok=aa")
            if not (drop and i == 5 and L == 2048):
                lines.append(f"{i} cand {L} rc=0 prompt {L} tok in {c + 0.001 * i:.3f} s tok={tok_c}")
    (o / "time.txt").write_text("\n".join(lines) + "\n")
    return str(o)


class Verdict(unittest.TestCase):
    def v(self, **kw):
        with tempfile.TemporaryDirectory() as d:
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = S.verdict(make(d, **kw))
            return rc, buf.getvalue().strip().splitlines()[-1]

    def test_keep(self):
        self.assertEqual(self.v(), (0, "K22-B verdict: KEEP"))

    def test_no_benefit(self):
        self.assertEqual(self.v(cand=(0.325, 5.20, 25.9))[1], "K22-B verdict: NO_BENEFIT")   # 2048 under 3%
        self.assertEqual(self.v(cand=(0.300, 5.35, 25.9))[1], "K22-B verdict: NO_BENEFIT")   # 32768 under 1.5%
        self.assertEqual(self.v(cand=(0.300, 5.20, 26.5))[1], "K22-B verdict: NO_BENEFIT")   # 130944 slower than base + spread

    def test_fail_and_invalid(self):
        self.assertEqual(self.v(differ=1), (1, "K22-B verdict: FAIL"))
        self.assertEqual(self.v(tok_c="bb"), (1, "K22-B verdict: FAIL"))
        self.assertEqual(self.v(t45=False), (1, "K22-B verdict: FAIL"))
        self.assertEqual(self.v(drop=True), (1, "K22-B verdict: INVALID"))


if __name__ == "__main__":
    unittest.main(verbosity=1)

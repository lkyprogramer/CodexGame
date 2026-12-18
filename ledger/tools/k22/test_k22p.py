#!/usr/bin/env python3
"""CPU tests for k22p_sum.py on synthetic run directories. usage: python3 -IB test_k22p.py"""
import contextlib
import importlib.util
import io
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("k22p_sum", HERE / "k22p_sum.py")
S = importlib.util.module_from_spec(spec)
spec.loader.exec_module(S)
LENGTHS = (32768, 130944, 200704)


def make(d, base=(5.30, 19.6, 40.0), cand=(5.15, 19.2, 39.4), differ=0, tok_c="aa", selftest="119 / 119 cases passed", drop=False):
    o = Path(d)
    (o / "ident.txt").write_text(f"f16 base rc=0\nf16 cand rc=0\nident f16: 4 files, 0 differ\nkv8 base rc=0\nkv8 cand rc=0\nident kv8: 3 files, {differ} differ\n")
    (o / "checks.txt").write_text(f"selftest rc=0 {selftest}\nt45 rc=0\n")
    lines = []
    for i in range(1, 6):
        for L, b, c in zip(LENGTHS, base, cand):
            lines.append(f"{i} base {L} rc=0 prompt {L} tok in {b + 0.01 * i:.3f} s tok=aa")
            if not (drop and i == 5 and L == 32768):
                lines.append(f"{i} cand {L} rc=0 prompt {L} tok in {c + 0.01 * i:.3f} s tok={tok_c}")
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
        self.assertEqual(self.v(), (0, "K22-P verdict: KEEP"))   # -2.8% / -2.0% / -1.5%

    def test_no_benefit(self):
        self.assertEqual(self.v(cand=(5.22, 19.2, 39.4))[1], "K22-P verdict: NO_BENEFIT")   # 32768 -1.5%
        self.assertEqual(self.v(cand=(5.15, 19.35, 39.4))[1], "K22-P verdict: NO_BENEFIT")   # 130944 -1.3%
        self.assertEqual(self.v(cand=(5.15, 19.2, 39.7))[1], "K22-P verdict: NO_BENEFIT")   # 200704 -0.75%

    def test_fail_and_invalid(self):
        self.assertEqual(self.v(differ=1), (1, "K22-P verdict: FAIL"))
        self.assertEqual(self.v(tok_c="bb"), (1, "K22-P verdict: FAIL"))
        self.assertEqual(self.v(selftest="117 / 117 cases passed")[1], "K22-P verdict: FAIL")
        self.assertEqual(self.v(drop=True), (1, "K22-P verdict: INVALID"))


if __name__ == "__main__":
    unittest.main(verbosity=1)

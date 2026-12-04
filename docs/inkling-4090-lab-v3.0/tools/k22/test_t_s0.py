#!/usr/bin/env python3
"""CPU tests for t_s0_sum.py on synthetic run directories. usage: python3 -IB test_t_s0.py"""
import contextlib
import importlib.util
import io
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("t_s0_sum", HERE / "t_s0_sum.py")
S = importlib.util.module_from_spec(spec)
spec.loader.exec_module(S)


def make(d, t2048=(4.2, 19.5, 40.0), t4096=(4.0, 18.8, 38.6), peak=(20000, 22000, 23000), fail=None, drop=False):
    o = Path(d)
    lines = []
    for i in (1, 2, 3):
        for L, a, b, p in zip((32768, 130944, 200704), t2048, t4096, peak):
            lines.append(f"{i} t2048 {L} rc=0 prompt {L} tok in {a + 0.01 * i:.3f} s tok=aa peak_mib={p - 900}")
            if drop and i == 3 and L == 130944:
                continue
            if fail == L:
                lines.append(f"{i} t4096 {L} rc=1 tok=e3b0c44298fc1c14 peak_mib={p}")
            else:
                lines.append(f"{i} t4096 {L} rc=0 prompt {L} tok in {b + 0.01 * i:.3f} s tok=aa peak_mib={p}")
    (o / "time.txt").write_text("\n".join(lines) + "\n")
    (o / "logits.txt").write_text("logits lf x.f32: n 1 identical False max_abs 0.01 kl 1e-6 top1_same True\n")
    return str(o)


class Verdict(unittest.TestCase):
    def v(self, **kw):
        with tempfile.TemporaryDirectory() as d:
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = S.verdict(make(d, **kw))
            return rc, buf.getvalue().strip().splitlines()[-1]

    def test_go(self):
        self.assertEqual(self.v(), (0, "K22-T step 0 verdict: GO_T"))   # -3.6% / -3.5%

    def test_no_benefit(self):
        self.assertEqual(self.v(t4096=(4.0, 19.0, 38.6))[1], "K22-T step 0 verdict: NO_BENEFIT")   # 130944 -2.6%

    def test_no_fit(self):
        self.assertEqual(self.v(peak=(20000, 22000, 23600))[1], "K22-T step 0 verdict: NO_FIT")
        self.assertEqual(self.v(fail=200704), (0, "K22-T step 0 verdict: NO_FIT"))

    def test_invalid(self):
        self.assertEqual(self.v(drop=True), (1, "K22-T step 0 verdict: INVALID"))


if __name__ == "__main__":
    unittest.main(verbosity=1)

#!/usr/bin/env python3
"""CPU tests for n2_s0_sum.py (synthetic run directories). usage: python3 -IB test_n2_s0.py"""
import contextlib
import importlib.util
import io
import tempfile
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location("n2_s0_sum", Path(__file__).resolve().parent / "n2_s0_sum.py")
S = importlib.util.module_from_spec(spec)
spec.loader.exec_module(S)


def make(d, rates=(160.0, 320.0, 290.0, 640.0), runs=3, reps=5, fail_run=0):
    o = Path(d)
    status = ["nvcc rc=0"]
    for i in range(1, runs + 1):
        lines = ["gpu NVIDIA GeForce RTX 4090 sms 128 blocks 512 warps_per_block 8 tiles_per_warp 16 iters 8192"]
        for r in range(reps):
            for k, t in zip(("f32acc", "f16acc", "f16flush", "int8"), rates):
                lines.append(f"kernel {k} rep {r} ms 10.000 tflops {t - r:.1f}")
        (o / f"run_{i}.txt").write_text("\n".join(lines) + "\nsink 1\n")
        status.append(f"run {i} rc={1 if i == fail_run else 0}")
    (o / "STATUS").write_text("\n".join(status) + "\n")
    return str(o)


class Verdict(unittest.TestCase):
    def v(self, **kw):
        with tempfile.TemporaryDirectory() as d:
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = S.verdict(make(d, **kw))
            return rc, buf.getvalue().strip().splitlines()[-1]

    def test_go(self):
        self.assertEqual(self.v(), (0, "K22-N2 step 0 verdict: GO"))
        self.assertEqual(self.v(rates=(160.0, 288.0, 256.0, 640.0)), (0, "K22-N2 step 0 verdict: GO"))   # exactly 1.8x / 1.6x

    def test_no_benefit(self):
        self.assertEqual(self.v(rates=(160.0, 280.0, 290.0, 640.0)), (0, "K22-N2 step 0 verdict: NO_BENEFIT"))
        self.assertEqual(self.v(rates=(160.0, 320.0, 250.0, 640.0)), (0, "K22-N2 step 0 verdict: NO_BENEFIT"))
        self.assertEqual(self.v(rates=(160.0, 165.0, 160.0, 640.0)), (0, "K22-N2 step 0 verdict: NO_BENEFIT"))

    def test_invalid(self):
        self.assertEqual(self.v(rates=(160.0, 320.0, 290.0, 400.0)), (1, "K22-N2 step 0 verdict: INVALID"))
        self.assertEqual(self.v(fail_run=2), (1, "K22-N2 step 0 verdict: INVALID"))
        self.assertEqual(self.v(runs=2), (1, "K22-N2 step 0 verdict: INVALID"))
        self.assertEqual(self.v(reps=4), (1, "K22-N2 step 0 verdict: INVALID"))


if __name__ == "__main__":
    unittest.main(verbosity=1)

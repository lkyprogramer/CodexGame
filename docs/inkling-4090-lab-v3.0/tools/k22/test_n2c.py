#!/usr/bin/env python3
"""CPU tests for n2c_sum.py (synthetic run directories). usage: python3 -IB test_n2c.py"""
import contextlib
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location("n2c_sum", Path(__file__).resolve().parent / "n2c_sum.py")
S = importlib.util.module_from_spec(spec)
spec.loader.exec_module(S)
ARMS = ("off", "fp4", "fp4h32")


def make(d, kmax=None, t=None, differ=0, drop=False, complete=True):
    kmax = {"off": 0.99, "fp4": 2.04, "fp4h32": 1.40, **(kmax or {})}
    t = {"off": (4.480, 22.700), "fp4": (4.230, 21.740), "fp4h32": (4.270, 21.900), **(t or {})}
    o = Path(d)
    num = ["ref rc=0"]
    for a in ARMS:
        (o / a).mkdir()
        ok = kmax[a] <= 2
        j = {"complete": complete, "problems": [], "passed": ok and complete,
             "checks": {"argmax": {"flips": 0, "flips_at_margin_ge_limit": [], "ok": True},
                        "kl.max": {"ratio": kmax[a], "ok": ok}, "kl.mean": {"ratio": 0.9, "ok": True}}}
        (o / a / "num3_b_prefill.json").write_text(json.dumps(j))
        num += [f"dump {a} rc=0", f"num-3 {a} rc={0 if ok and complete else 1}"]
    num += [f"ident off main: 672 files, {differ} differ", "ident fp4 ref: 672 files, 0 differ",
            "ident fp4 step: 336 files, 0 differ", "ident fp4h32 step: 336 files, 0 differ"]
    (o / "num.txt").write_text("\n".join(num) + "\n")
    lines = []
    for i in range(1, 4):
        for L, k in ((32768, 0), (130944, 1)):
            for a in ARMS:
                if drop and i == 3 and a == "fp4h32" and L == 130944:
                    continue
                lines.append(f"{i} {a} {L} rc=0 prompt {L} tok in {t[a][k] + 0.001 * i:.3f} s tok=aa")
    (o / "time.txt").write_text("\n".join(lines) + "\n")
    return str(o)


class Verdict(unittest.TestCase):
    def v(self, **kw):
        with tempfile.TemporaryDirectory() as d:
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = S.verdict(make(d, **kw))
            return rc, buf.getvalue().strip().splitlines()[-1]

    def test_go(self):
        self.assertEqual(self.v(), (0, "K22-N2c verdict: GO fp4h32 (next: G2 and num-4L with ASTRAL_F16ACC=fp4h32)"))

    def test_no_go(self):
        self.assertEqual(self.v(kmax={"fp4h32": 2.01}), (0, "K22-N2c verdict: NO_GO"))
        self.assertEqual(self.v(t={"fp4h32": (4.360, 21.9)}), (0, "K22-N2c verdict: NO_GO"))   # -2.7%

    def test_invalid(self):
        self.assertEqual(self.v(differ=1), (1, "K22-N2c verdict: INVALID"))
        self.assertEqual(self.v(drop=True), (1, "K22-N2c verdict: INVALID"))
        self.assertEqual(self.v(complete=False), (1, "K22-N2c verdict: INVALID"))
        self.assertEqual(self.v(kmax={"fp4": 1.9}), (1, "K22-N2c verdict: INVALID"))   # control fp4 must reproduce N2's failure


if __name__ == "__main__":
    unittest.main(verbosity=1)

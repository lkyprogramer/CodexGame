#!/usr/bin/env python3
"""CPU tests for n2b_sum.py (synthetic run directories). usage: python3 -IB test_n2b.py"""
import contextlib
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location("n2b_sum", Path(__file__).resolve().parent / "n2b_sum.py")
S = importlib.util.module_from_spec(spec)
spec.loader.exec_module(S)
OFF = {32768: 4.480, 130944: 22.700}


def make(d, kmax=None, t=None, differ=0, drop=False, dump_rc=0, complete=True):
    kmax = {"off": 0.99, "1": 2.04, "fp4": 1.50, "q8": 1.20, **(kmax or {})}
    t = {"off": (4.480, 22.700), "1": (4.110, 21.300), "fp4": (4.250, 21.900), "q8": (4.380, 22.300), **(t or {})}
    o = Path(d)
    num = ["ref rc=0"]
    for a in ("off", "1", "fp4", "q8"):
        (o / a).mkdir()
        ok = kmax[a] <= 2
        j = {"complete": complete, "problems": [] if complete else ["candidate: missing"], "passed": ok and complete,
             "checks": {"argmax": {"flips": 0, "flips_at_margin_ge_limit": [], "ok": True},
                        "kl.max": {"ratio": kmax[a], "ok": ok}, "kl.mean": {"ratio": 0.9, "ok": True}}}
        (o / a / "num3_b_prefill.json").write_text(json.dumps(j))
        num += [f"dump {a} rc={dump_rc}", f"num-3 {a} rc={0 if ok and complete else 1}"]
    num += [f"ident off main: 672 files, {differ} differ", "ident 1 ref: 672 files, 0 differ"]
    num += [f"ident {a} step: 336 files, 0 differ" for a in ("1", "fp4", "q8")]
    (o / "num.txt").write_text("\n".join(num) + "\n")
    lines = []
    for i in range(1, 4):
        for L, k in ((32768, 0), (130944, 1)):
            for a in ("off", "1", "fp4", "q8"):
                if drop and i == 3 and a == "q8" and L == 130944:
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
        self.assertEqual(self.v(), (0, "K22-N2b verdict: GO fp4 (next: G2 and num-4L with ASTRAL_F16ACC=fp4)"))   # q8 only -2.2%
        self.assertEqual(self.v(t={"q8": (4.300, 22.3)}), (0, "K22-N2b verdict: GO fp4 q8 (next: G2 and num-4L with ASTRAL_F16ACC=fp4)"))
        self.assertEqual(self.v(kmax={"fp4": 2.3}, t={"q8": (4.300, 22.3)}), (0, "K22-N2b verdict: GO q8 (next: G2 and num-4L with ASTRAL_F16ACC=q8)"))

    def test_no_go(self):
        self.assertEqual(self.v(kmax={"fp4": 2.3}), (0, "K22-N2b verdict: NO_GO"))
        self.assertEqual(self.v(t={"fp4": (4.400, 21.9)}), (0, "K22-N2b verdict: NO_GO"))   # fp4 only -1.8%

    def test_invalid(self):
        self.assertEqual(self.v(differ=2), (1, "K22-N2b verdict: INVALID"))
        self.assertEqual(self.v(drop=True), (1, "K22-N2b verdict: INVALID"))
        self.assertEqual(self.v(dump_rc=1), (1, "K22-N2b verdict: INVALID"))
        self.assertEqual(self.v(complete=False), (1, "K22-N2b verdict: INVALID"))
        self.assertEqual(self.v(kmax={"1": 1.9}), (1, "K22-N2b verdict: INVALID"))   # control 1 must reproduce N2's failure
        self.assertEqual(self.v(kmax={"off": 2.1}), (1, "K22-N2b verdict: INVALID"))


if __name__ == "__main__":
    unittest.main(verbosity=1)

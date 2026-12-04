#!/usr/bin/env python3
"""CPU tests for a2b_s0_sum.py (synthetic run directories). usage: python3 -IB test_a2b_s0.py"""
import contextlib
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location("a2b_s0_sum", Path(__file__).resolve().parent / "a2b_s0_sum.py")
S = importlib.util.module_from_spec(spec)
spec.loader.exec_module(S)


def make(d, p22=1.3, ph=1.3, ovf=0, v8=1e-2, rc="trace rc=0", visits=8, skip_len=None, heads=3, at=None):
    o = Path(d)
    (o / "trace").mkdir()
    (o / "rc.txt").write_text(rc + "\n")
    lines = []
    for L in (32768, 65536, 130944):
        if L == skip_len:
            continue
        for v in range(visits):
            forms = {}
            for f, x in (("v8", 1.0), ("h16", 1.01), ("p8s", 1.6), ("p8t", 1.3), ("p8t_h", ph if at in (None, L) else 1.3), ("p8t_22", p22 if at in (None, L) else 1.3)):
                forms[f] = {"out_rel_per_head": [v8 * x] * heads, "vs_v8_per_head": [v8 * (x - 1.0)] * heads, "mass_err_per_head": [1e-4] * heads,
                            "f16_overflows": ovf if f == "p8t_h" else 0, "out_rel": {"mean": v8 * x, "max": v8 * x}}
            lines.append(json.dumps({"len": L, "visit": v, "layer": v, "attn": {"pv_sim": {"forms": forms}}}))
            lines.append(json.dumps({"len": L, "visit": v, "layer": v, "attn": {}}))
    (o / "trace" / "trace.jsonl").write_text("\n".join(lines) + "\n")
    return str(o)


class Verdict(unittest.TestCase):
    def v(self, **kw):
        old = S.HEADS
        S.HEADS = 3
        try:
            with tempfile.TemporaryDirectory() as d:
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    rc = S.verdict(make(d, **kw))
                return rc, buf.getvalue().strip().splitlines()[-1].split()[-1]
        finally:
            S.HEADS = old

    def test_go(self):
        self.assertEqual(self.v(), (0, "GO_AB"))
        self.assertEqual(self.v(p22=1.5, ph=1.5, v8=0.25), (0, "GO_AB"))   # the limit itself passes (values exact in binary)
        self.assertEqual(self.v(ph=1.6), (0, "GO_B"))
        self.assertEqual(self.v(p22=1.6), (0, "GO_A"))
        self.assertEqual(self.v(p22=1.6, ph=1.6), (0, "NO_GO"))

    def test_every_length(self):
        self.assertEqual(self.v(p22=1.6, at=130944), (0, "GO_A"))   # one length over the limit fails B
        self.assertEqual(self.v(ph=1.6, at=32768), (0, "GO_B"))

    def test_overflow_fails_a(self):
        self.assertEqual(self.v(ovf=1), (0, "GO_B"))
        self.assertEqual(self.v(ovf=1, p22=1.6), (0, "NO_GO"))

    def test_invalid(self):
        self.assertEqual(self.v(rc="trace rc=1"), (1, "INVALID"))
        self.assertEqual(self.v(skip_len=65536), (1, "INVALID"))
        self.assertEqual(self.v(visits=7), (1, "INVALID"))
        self.assertEqual(self.v(heads=2), (1, "INVALID"))
        self.assertEqual(self.v(v8=0.0), (1, "INVALID"))


if __name__ == "__main__":
    unittest.main(verbosity=1)

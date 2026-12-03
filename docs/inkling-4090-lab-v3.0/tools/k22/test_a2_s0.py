#!/usr/bin/env python3
"""CPU tests for a2_s0_sum.py (synthetic run directories). usage: python3 -IB test_a2_s0.py"""
import contextlib
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location("a2_s0_sum", Path(__file__).resolve().parent / "a2_s0_sum.py")
S = importlib.util.module_from_spec(spec)
spec.loader.exec_module(S)


def make(d, i8=1.1, i8s=1.05, rc="trace rc=0", visits=8, skip_len=None):
    o = Path(d)
    (o / "trace").mkdir()
    (o / "rc.txt").write_text(rc + "\n")
    lines = []
    for L in (32768, 65536, 130944):
        if L == skip_len:
            continue
        for v in range(visits):
            forms = {}
            for f, x in (("kv8", 1.0), ("i8", i8), ("i8s", i8s), ("f8", 2.5)):
                forms[f] = {"kl_per_head": [1e-4 * x] * 3, "out_rel_per_head": [1e-2 * x] * 3, "logit_rms_pw": {"mean": 0.1 * x, "max": 0.2 * x}}
            q = {"forms": forms, "k_channels": [{"chan_rms_max_over_median": 4.0, "row_crest_p99": 5.0, "mean_rms_over_rms": 0.3, "row_crest_median": 3.0, "chan_rms_max_over_min": 9.0}]}
            lines.append(json.dumps({"len": L, "visit": v, "layer": v, "attn": {"qk_sim": q}}))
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
                return rc, buf.getvalue().strip().splitlines()[-1]
        finally:
            S.HEADS = old

    def test_go(self):
        self.assertEqual(self.v(), (0, "K22-A step 2a step 0 verdict: GO_I8"))
        self.assertEqual(self.v(i8=1.3), (0, "K22-A step 2a step 0 verdict: GO_I8S"))
        self.assertEqual(self.v(i8=1.3, i8s=1.3), (0, "K22-A step 2a step 0 verdict: NO_GO"))

    def test_invalid(self):
        self.assertEqual(self.v(rc="trace rc=1"), (1, "K22-A step 2a step 0 verdict: INVALID"))
        self.assertEqual(self.v(visits=7), (1, "K22-A step 2a step 0 verdict: INVALID"))
        self.assertEqual(self.v(skip_len=65536), (1, "K22-A step 2a step 0 verdict: INVALID"))


if __name__ == "__main__":
    unittest.main(verbosity=1)

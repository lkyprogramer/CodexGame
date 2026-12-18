#!/usr/bin/env python3
"""Tests for tools/q4/xb01_bpb.py."""
import math
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools", "q4"))
import xb01_bpb as x  # noqa: E402


def row(item, nll, nbytes, w="w"):
    return {"item": item, "window_sha256": w + item, "receipt": {"quality": {"nll_nats": nll, "scored_bytes": nbytes}}}


class BpbTest(unittest.TestCase):
    def test_groups_and_difference(self):
        a = {i: row(i, 100 * math.log(2), 100) for i in ("e1s/en/000", "e1s/en/001", "e1l/en/0/4k", "e1l/en/1/4k", "e1l/en/0/124k")}
        b = {i: row(i, 110 * math.log(2), 100) for i in ("e1s/en/000", "e1s/en/001", "e1l/en/0/4k", "e1l/en/1/4k")}
        b["e1s/en/001"] = row("e1s/en/001", 110 * math.log(2), 104)
        r = x.compare(a, b, reps=200)
        self.assertEqual(r["common_items"], 4)
        self.assertEqual(r["only_inkling"], ["e1l/en/0/124k"])
        self.assertEqual(sorted(r["groups"]), ["e1l/en/4k", "e1s/en"])
        g = r["groups"]["e1l/en/4k"]
        self.assertAlmostEqual(g["inkling"], 1.0)
        self.assertAlmostEqual(g["qwen4"], 1.1)
        self.assertAlmostEqual(g["qwen4_minus_inkling"], 0.1)
        self.assertAlmostEqual(r["groups"]["e1s/en"]["qwen4"], 220 / 204)
        self.assertEqual(r["scored_bytes_differ"], 1)
        self.assertAlmostEqual(r["scored_bytes_max_rel_diff"], 0.04)

    def test_window_mismatch_excluded(self):
        a = {"e1s/py/000": row("e1s/py/000", 1.0, 10), "e1s/py/001": row("e1s/py/001", 1.0, 10)}
        b = {"e1s/py/000": row("e1s/py/000", 1.0, 10, w="other"), "e1s/py/001": row("e1s/py/001", 2.0, 10)}
        r = x.compare(a, b, reps=50)
        self.assertEqual(r["window_mismatch"], ["e1s/py/000"])
        self.assertEqual(r["groups"]["e1s/py"]["items"], 1)


if __name__ == "__main__":
    unittest.main()

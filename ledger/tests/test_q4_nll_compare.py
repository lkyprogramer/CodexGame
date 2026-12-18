#!/usr/bin/env python3
"""Tests for tools/q4/q4_nll_compare.py."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools", "q4"))
import q4_nll_compare as c  # noqa: E402


def row(item, nll, w="w"):
    return {"item": item, "token_nll": nll, "window_sha256": w, "first_scored_byte": 0}


class Compare(unittest.TestCase):
    def test_ratio_and_groups(self):
        ref = {"e1s/en/001": row("e1s/en/001", [1.0, 1.0]), "e1l/zh/x/4k": row("e1l/zh/x/4k", [2.0])}
        test = {"e1s/en/001": row("e1s/en/001", [1.0, 1.2]), "e1l/zh/x/4k": row("e1l/zh/x/4k", [2.0])}
        errs, info = c.compare(ref, test, boot=200)
        self.assertEqual(errs, [])
        self.assertAlmostEqual(info["groups"]["e1s/en"]["ratio"], 1.1)
        self.assertAlmostEqual(info["groups"]["e1l/zh/4k"]["ratio"], 1.0)
        self.assertAlmostEqual(info["pooled_ratio"], 4.2 / 4.0)
        self.assertEqual(info["identical_items"], 1)
        self.assertAlmostEqual(info["share_tokens_delta_over_0_05"], 1 / 3)

    def test_longdoc_bins_are_groups(self):
        ref = {"lb/t17/8192": row("lb/t17/8192", [1.0]), "lb/t17/16384": row("lb/t17/16384", [2.0])}
        test = {"lb/t17/8192": row("lb/t17/8192", [1.1]), "lb/t17/16384": row("lb/t17/16384", [2.0])}
        errs, info = c.compare(ref, test, boot=50)
        self.assertEqual(sorted(info["groups"]), ["lb/t17/16384", "lb/t17/8192"])
        self.assertAlmostEqual(info["groups"]["lb/t17/8192"]["ratio"], 1.1)

    def test_mismatches_are_errors(self):
        ref = {"a/b/1": row("a/b/1", [1.0, 2.0])}
        self.assertTrue(c.compare(ref, {"a/b/1": row("a/b/1", [1.0])})[0])
        self.assertTrue(c.compare(ref, {"a/b/1": row("a/b/1", [1.0, 2.0], w="v")})[0])
        self.assertTrue(c.compare(ref, {"a/b/1": row("a/b/1", [1.0, float("nan")])})[0])
        self.assertTrue(c.compare(ref, {"x/y/2": row("x/y/2", [1.0])})[0])


if __name__ == "__main__":
    unittest.main()

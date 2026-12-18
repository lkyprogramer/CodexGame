#!/usr/bin/env python3
"""Tests for tools/q4/q4_needle.py (prompt construction only; no server)."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools", "q4"))
import q4_needle as n  # noqa: E402

TEXT = "".join("line %04d of the haystack\n" % i for i in range(1000))


class Build(unittest.TestCase):
    def test_single_places_fact_at_depth(self):
        q = n.build(TEXT, len(TEXT), 0.5, 31529, "single", "neutral")
        self.assertIn("\nThe special magic number for this document is 31529.\n", q)
        at = q.index("31529")
        self.assertAlmostEqual(at / len(TEXT), 0.5, delta=0.03)
        self.assertTrue(q.endswith("Answer with the number only."))

    def test_vt_order_and_hops(self):
        q = n.build(TEXT, len(TEXT), 0.6, 4242, "vt", "neutral")
        a, b, c = (q.index("VAR QPZ = 4242."), q.index("VAR MKD = VAR QPZ."), q.index("VAR RTL = VAR MKD."))
        self.assertLess(a, b)
        self.assertLess(b, c)
        self.assertAlmostEqual(a / len(TEXT), 0.3, delta=0.03)
        self.assertAlmostEqual(c / len(TEXT), 0.8, delta=0.03)
        self.assertEqual(q.count("4242"), 1)
        self.assertIn("value of VAR RTL", q)

    def test_cut_at_line_break(self):
        q = n.build(TEXT, 1000, 0.5, 1, "single", "secret")
        hay = q.split("\n\nWhat is the secret pass key")[0]
        self.assertTrue(hay.endswith("\n"))
        self.assertNotIn("line 0040", hay)


class Fit(unittest.TestCase):
    def test_lumpy_counts_end_in_range(self):
        # counts jump in steps of 37 tokens (long lines); the target sits between steps
        make = lambda c: c
        count = lambda c: (c // 300) * 37
        q, k = n.fit(make, count, 10 ** 6, 400000, 32768)
        self.assertLessEqual(k, 32768)
        self.assertGreaterEqual(k, n.FIT_LO * 32768)

    def test_best_below_when_range_unreachable(self):
        make = lambda c: c
        count = lambda c: (c // 5000) * 400
        q, k = n.fit(make, count, 10 ** 6, 400000, 1000)
        self.assertEqual(k, 800)

    def test_corpus_too_short(self):
        with self.assertRaises(SystemExit):
            n.fit(lambda c: c, lambda c: c // 10, 1000, 2000, 5000)


if __name__ == "__main__":
    unittest.main()

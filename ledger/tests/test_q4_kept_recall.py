#!/usr/bin/env python3
"""Tests for tools/q4/q4_kept_recall.py (skipped without numpy)."""
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools", "q4"))
try:
    import numpy as np
    import q4_kept_recall as kr
except ImportError:  # the control box has no numpy; the 4090 venv does
    np = None


def write(path, rows):
    flat = []
    for r in rows:
        flat += [len(r)] + list(r)
    np.array(flat, dtype="<u4").tofile(path)


@unittest.skipIf(np is None, "numpy")
class Recall(unittest.TestCase):
    def test_recall(self):
        with tempfile.TemporaryDirectory() as d:
            a, b = os.path.join(d, "a.L3.kept.u32"), os.path.join(d, "b.L3.kept.u32")
            write(a, [[0], [0, 1], [1, 2, 3, 4], [5, 6]])
            write(b, [[0], [0, 1], [1, 2, 3, 9], [5, 6]])
            r = kr.recall(kr.load(a), kr.load(b), 2, 1)
            self.assertEqual(r["positions"], 2)
            self.assertAlmostEqual(r["mean"], (0.75 + 1.0) / 2)
            self.assertAlmostEqual(r["identical_share"], 0.5)

    def test_truncated(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "t.u32")
            np.array([3, 1, 2], dtype="<u4").tofile(p)
            with self.assertRaises(SystemExit):
                kr.load(p)


if __name__ == "__main__":
    unittest.main()

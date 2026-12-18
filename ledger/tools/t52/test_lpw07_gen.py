#!/usr/bin/env python3
"""CPU test for lpw07_gen.py: the sealed set rebuilds to the seal, LPW03_LIMIT selects per family, and the scorer controls
stay on lpw_data2's train split (no model, no sandbox). usage: python3 -IB test_lpw07_gen.py"""
import importlib.util
import os
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("lpw07_gen", HERE / "lpw07_gen.py")
G7 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(G7)


class Sealed(unittest.TestCase):
    def test_seal_and_limit(self):
        os.environ.pop("LPW03_LIMIT", None)
        probs, h = G7.problems()
        self.assertEqual(h, G7.SEAL)
        self.assertEqual(len(probs), 768)
        self.assertEqual({p["split"] for p in probs}, {"test"})
        self.assertEqual([p["id"] for p in probs], sorted(p["id"] for p in probs))
        rep, _ = G7.sealed(8)
        self.assertEqual(len(rep), 32)
        self.assertEqual({p["family"] for p in rep}, {"code", "math", "struct", "retr"})

    def test_controls_use_lpw_data2_train(self):
        probs, h = G7.problems(("train",), 0)
        self.assertNotEqual(h, G7.SEAL)
        self.assertEqual({p["split"] for p in probs}, {"train"})


if __name__ == "__main__":
    unittest.main(verbosity=1)

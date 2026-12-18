#!/usr/bin/env python3
"""CPU test for k22e_s0.py on a synthetic nsys-style sqlite. usage: python3 -IB test_k22e_s0.py"""
import importlib.util
import sqlite3
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("k22e_s0", HERE / "k22e_s0.py")
S = importlib.util.module_from_spec(spec)
spec.loader.exec_module(S)


class Summary(unittest.TestCase):
    def test_grids(self):
        with tempfile.TemporaryDirectory() as d:
            db = str(Path(d) / "t.sqlite")
            con = sqlite3.connect(db)
            con.execute("CREATE TABLE StringIds (id INTEGER, value TEXT)")
            con.execute("CREATE TABLE CUPTI_ACTIVITY_KIND_KERNEL (shortName INTEGER, gridX INTEGER, gridY INTEGER, gridZ INTEGER, start INTEGER, end INTEGER)")
            con.executemany("INSERT INTO StringIds VALUES (?, ?)", [(1, "astral_gemm_q8_0_mma3"), (2, "astral_gemm_q8_0_mma4"), (3, "astral_ink_mix")])
            con.executemany("INSERT INTO CUPTI_ACTIVITY_KIND_KERNEL VALUES (?, ?, ?, ?, ?, ?)", [
                (1, 48, 32, 1, 0, 300_000), (1, 48, 32, 1, 0, 300_000), (2, 24, 16, 1, 0, 250_000), (3, 1, 2048, 1, 0, 1_000_000)])
            con.commit()
            con.close()
            s = S.summary(db)
        self.assertEqual(s["kernel_ms"], 1.9)
        self.assertEqual(s["launches"], 4)
        self.assertEqual(s["top"][0], ["astral_ink_mix", 1.0])
        self.assertEqual(s["q8_grids"], {"astral_gemm_q8_0_mma3 48x32x1": [2, 0.6], "astral_gemm_q8_0_mma4 24x16x1": [1, 0.25]})


if __name__ == "__main__":
    unittest.main(verbosity=1)

#!/usr/bin/env python3
"""CPU test for k22n_s0.py on a synthetic nsys-style sqlite. usage: python3 -IB test_k22n_s0.py"""
import importlib.util
import sqlite3
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("k22n_s0", HERE / "k22n_s0.py")
S = importlib.util.module_from_spec(spec)
spec.loader.exec_module(S)


class Summary(unittest.TestCase):
    def test_family(self):
        self.assertEqual(S.family("astral_gemm_q8_0_mma2"), "q8_0 mma2")
        self.assertEqual(S.family("astral_gemm_nvfp4_mma"), "nvfp4 mma")
        self.assertEqual(S.family("astral_gemm_nvfp4_mma4_situ"), "nvfp4 mma4_situ")
        self.assertEqual(S.family("astral_gemm_q8_0_mma4i"), "q8_0 mma4i")
        self.assertEqual(S.family("astral_gemm_nvfp4_mma4i"), "nvfp4 mma4i")
        self.assertEqual(S.family("astral_sum_splits_f32"), "split-k helpers")
        self.assertIsNone(S.family("astral_gemm_nvfp4_wgmma2"))
        self.assertIsNone(S.family("astral_ink_mix"))

    def test_summary(self):
        with tempfile.TemporaryDirectory() as d:
            db = str(Path(d) / "t.sqlite")
            con = sqlite3.connect(db)
            con.execute("CREATE TABLE StringIds (id INTEGER, value TEXT)")
            con.execute("CREATE TABLE CUPTI_ACTIVITY_KIND_KERNEL (shortName INTEGER, start INTEGER, end INTEGER)")
            con.executemany("INSERT INTO StringIds VALUES (?, ?)", [
                (1, "astral_gemm_q8_0_mma3"), (2, "astral_gemm_nvfp4_mma2"), (3, "astral_ink_mix"), (4, "astral_zero_f32")])
            con.executemany("INSERT INTO CUPTI_ACTIVITY_KIND_KERNEL VALUES (?, ?, ?)", [
                (1, 0, 300_000), (1, 0, 300_000), (2, 0, 2_000_000), (3, 0, 1_000_000), (4, 0, 400_000)])
            con.commit()
            con.close()
            s = S.summary(db)
        self.assertEqual(s["kernel_ms"], 4.0)
        self.assertEqual(s["launches"], 5)
        self.assertEqual(s["top"][0], ["astral_gemm_nvfp4_mma2", 2.0])
        self.assertEqual(s["families"], {"nvfp4 mma2": [1, 2.0, 50.0], "q8_0 mma3": [2, 0.6, 15.0], "split-k helpers": [1, 0.4, 10.0]})


if __name__ == "__main__":
    unittest.main(verbosity=1)

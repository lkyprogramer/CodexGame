#!/usr/bin/env python3
"""Tests for tools/q4/q4_17_budget.py on the receipts checked into tools/q4/results."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools", "q4"))
import q4_17_budget as b  # noqa: E402

RES = os.path.join(HERE, "..", "tools", "q4", "results")
MIB = 1 << 20


class Budget(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m = b.measure(RES)

    def test_measured_values_match_the_f03_record(self):
        m = self.m
        self.assertEqual(m["session_slope"], 22016)
        self.assertEqual(m["qsa_kv_per_token"], 20480)  # 10 layers x (K, V) x 2 heads x 256 x f16
        self.assertEqual(m["block_keys_per_token"], 1280)
        self.assertEqual(round(m["weight_overshoot"] / MIB, 1), 251.7)
        self.assertEqual(round(m["context"] / MIB, 1), 395.2)

    def test_projection_adds_up(self):
        p = b.project(self.m, 206848)
        self.assertAlmostEqual(sum(p["items_mib"].values()), p["used_mib"], delta=0.5)
        last = p["levers_cumulative"][-1]["headroom_after_mib"]
        saved = sum(r["saving_mib"] for r in p["levers_cumulative"])
        self.assertAlmostEqual(p["headroom_mib"] + saved, last, delta=0.5)

    def test_max_capacity_agrees_with_projection(self):
        # The last stack equals the first five cumulative levers of project(): at its maximum
        # capacity the projected headroom is still >= 0, and 200 tokens later it is negative.
        m, stack = self.m, b.STACKS[-1]
        self.assertEqual([r["lever"] for r in b.project(m, 1)["levers_cumulative"][:5]], stack)
        cap = b.max_capacity(m, stack)
        self.assertGreaterEqual(b.project(m, cap)["levers_cumulative"][4]["headroom_after_mib"], 0)
        self.assertLess(b.project(m, cap + 200)["levers_cumulative"][4]["headroom_after_mib"], 0)
        p0 = b.max_capacity(m, [])
        self.assertGreaterEqual(b.project(m, p0)["headroom_mib"], 0)
        self.assertLess(b.project(m, p0 + 200)["headroom_mib"], 0)

    def test_fp8_scales_are_counted(self):
        # v3.0.235: one f32 scale per K or V row of 256 values (40 rows per token) and at most 10 B per
        # token for the block keys; GPT 20261207c's 31.6 MiB at 206,848.
        self.assertEqual(b.fp8_kv_saving(self.m), 10240 - 160)
        self.assertEqual(b.fp8_keys_saving(self.m), 960 - 10)
        self.assertEqual(round(160 * b.TARGET / MIB, 1), 31.6)

    def test_target_margins(self):
        # With the draft, the four levers no longer leave 512 MiB at 206,848; without it, two levers do.
        four = ["fp8_qsa_kv", "q8_dense", "fp8_block_keys", "weight_arena"]
        self.assertLess(b.margin_mib(self.m, four, b.TARGET), 512)
        self.assertGreater(b.margin_mib(self.m, four + ["draft_q8"], b.TARGET), 512)
        self.assertGreater(b.margin_mib(self.m, ["fp8_qsa_kv", "q8_dense"], b.TARGET, draft=False), 512)

    def test_levers_only_grow_capacity(self):
        caps = [b.max_capacity(self.m, s) for s in b.STACKS[2:]]
        self.assertEqual(caps, sorted(caps))


if __name__ == "__main__":
    unittest.main()

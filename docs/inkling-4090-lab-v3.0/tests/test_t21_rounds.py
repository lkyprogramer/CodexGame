"""T21 acceptance-log boundaries."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools/t21"))
from t21_rounds import OUTPUT_TOKENS, split_requests


def make_rounds(prompt):
    # k=6 and acc=6 advances the session position by 7 per round.
    return [dict(pos=pos, k=6, acc=6, ms=1.0) for pos in range(prompt, prompt + OUTPUT_TOKENS - 1, 7)]


class T21RoundsTest(unittest.TestCase):
    def setUp(self):
        self.order = [{"set": "sn", "case": 0, "ids": [1] * 38}, {"set": "lc", "case": 0, "ids": [2] * 16384}]
        self.rounds = make_rounds(38) + make_rounds(16384)

    def test_two_startup_drafts_excluded_and_requests_fully_consumed(self):
        startup = [{"pos": pos, "k": 6, "acc": 0, "ms": 1.0} for pos in (4, 5, 6, 7) * 2]
        self.assertEqual(split_requests(startup + self.rounds, self.order, len(startup)),
                         [make_rounds(38), make_rounds(16384)])

    def test_reject_wrong_positions_and_missing_or_extra_rounds(self):
        for rounds in (self.rounds[1:], self.rounds[:-1], self.rounds + self.rounds[-1:]):
            with self.assertRaises(ValueError):
                split_requests(rounds, self.order, 0)
        self.rounds[0] = dict(self.rounds[0], acc=1)
        with self.assertRaisesRegex(ValueError, "at pos 40"):
            split_requests(self.rounds, self.order, 0)

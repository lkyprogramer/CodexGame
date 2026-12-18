"""T62 step 0: the reader-window oracle of tools/t62/oracle.py."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "t62"))
import oracle


class T62Oracle(unittest.TestCase):
    def test_real_configuration_skips_99_of_100(self):
        self.assertEqual(oracle.skipped_chunks(204800, 2048, 8, 2048, 204800 + 2048), 99)

    def test_skipped_prefill_still_covers_the_first_round(self):
        for W in (4, 16, 128, 2048):
            for B in (1, 4, 8):
                for P in (0, 1, W, 2 * W + 1, 204800):
                    cap = P + B + 8
                    s = oracle.skipped_chunks(P, W, B, 2048, cap)
                    self.assertTrue(oracle.check(P, W, B, 2048, cap, 2048, s))

    def test_one_chunk_too_many_is_caught(self):
        s = oracle.skipped_chunks(204800, 2048, 8, 2048, 204800 + 8)
        self.assertFalse(oracle.check(204800, 2048, 8, 2048, 204800 + 8, 2048, s + 1))


    def test_stress_cases_and_controls(self):
        n, bad, neg, caught = oracle.stress()
        self.assertEqual((n, bad, neg), (72, 0, caught))

    def test_tight_one_row_control(self):
        n, ok, caught = oracle.tight()
        self.assertEqual((ok, caught), (n, n))


if __name__ == "__main__":
    unittest.main()

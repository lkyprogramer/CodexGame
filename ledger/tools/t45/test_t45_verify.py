import json
from pathlib import Path
import struct
import tempfile
import unittest

from t45_verify import branches, compare, load_jobs


class TrueVerifyTest(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.directory = Path(workspace.name)
        self.verify = self.directory / "verify"
        self.decode = self.directory / "decode"
        self.verify.mkdir()
        self.decode.mkdir()
        self.frozen = self.directory / "manifest.tsv"
        self.frozen.write_text("boundary\t2,3,4\t0 1 2 0 1 0\n")
        self.evidence = self.verify / "rounds.jsonl"
        self.rounds = [
            {"case": "boundary", "pos": 2, "inputs": [2, 2], "outputs": [0]},
            {"case": "boundary", "pos": 3, "inputs": [0, 1], "outputs": [1, 0]},
        ]
        self.row = struct.pack("<3f", -0.5, 1, 2)
        self.k, self.vocab = 1, 3
        for stem in ("boundary_r2_3", "boundary_r2_4", "boundary_r3_4", "boundary_r3_5"):
            (self.verify / f"{stem}.verify1.f32").write_bytes(self.row)
            (self.decode / f"{stem}.decode.f32").write_bytes(self.row)

    def plan(self):
        self.evidence.write_text("\n".join(map(json.dumps, self.rounds)))
        return branches(load_jobs(self.frozen, self.k + 1, self.vocab), self.evidence, self.k)

    def compare(self):
        return compare(self.decode, self.verify, self.plan(), self.k, self.vocab, 0)

    def test_use_actual_rejected_draft_prefix_for_later_row(self):
        plan = self.plan()
        self.assertEqual(plan["boundary_r2"], ([2, 3, 4], [0, 1, 2, 2]))
        self.assertEqual(plan["boundary_r3"], ([2, 4, 5], [0, 1, 2, 0, 1]))
        self.assertEqual(self.compare(), [2, 2])

    def test_verify_only_perturbation_is_detected_even_after_rejected_draft(self):
        (self.verify / "boundary_r2_4.verify1.f32").write_bytes(struct.pack("<3f", -0.5, 1, 2.01))
        with self.assertRaisesRegex(ValueError, "length 4 row 1"):
            self.compare()

    def test_verify_row_must_be_present_with_full_finite_vocabulary(self):
        suspect = self.verify / "boundary_r2_4.verify1.f32"
        for invalid in (struct.pack("<3f", -0.5, float("nan"), 2), self.row[:-1]):
            suspect.write_bytes(invalid)
            with self.assertRaises(ValueError):
                self.compare()
        suspect.unlink()
        with self.assertRaisesRegex(ValueError, "missing or unexpected real verify"):
            self.compare()

    def test_wrong_or_missing_commit_evidence_fails(self):
        original = self.rounds
        for rounds in (original[:1], original + original[1:], [dict(original[0], outputs=[2]), original[1]],
                       [original[0], dict(original[1], pos=4)],
                       [dict(original[0], case="other"), original[1]]):
            self.rounds = rounds
            with self.subTest(rounds=rounds), self.assertRaises(ValueError):
                self.plan()

    def test_frozen_cases_have_unique_positions_and_names(self):
        self.frozen.write_text("boundary\t2,3,3,4\t0 1 2 0 1 0\n")
        with self.assertRaisesRegex(ValueError, "invalid frozen"):
            self.plan()


if __name__ == "__main__":
    unittest.main()

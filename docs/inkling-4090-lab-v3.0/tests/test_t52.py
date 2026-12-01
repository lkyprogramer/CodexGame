"""T52 LPW00 / LPW01 tools: the problem set is the frozen one and the scorer separates right from wrong (CPU, stdlib)."""
import hashlib
import json
import sys
import unittest
from pathlib import Path

T52 = Path(__file__).resolve().parents[1] / "tools" / "t52"
sys.path.insert(0, str(T52))

import lpw_data as D  # noqa: E402


class T52Data(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.probs = D.build()
        cls.contract = json.loads((T52 / "contract.json").read_text())

    def test_problem_set_is_the_frozen_one(self):
        got = hashlib.sha256(json.dumps(self.probs, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
        self.assertEqual(got, self.contract["pilot"]["problems"]["build_sha256"])
        self.assertEqual(len(self.probs), 128)
        self.assertEqual({p["family"]: sum(q["family"] == p["family"] for q in self.probs) for p in self.probs},
                         {"code": 48, "math": 32, "struct": 32, "retr": 16})
        self.assertEqual(len({p["prompt"] for p in self.probs}), 128)

    def test_scorer_accepts_the_answer_and_rejects_corruptions(self):
        sample = [p for p in self.probs if p["family"] != "code"] + [self.probs[32], self.probs[40]]
        for p in sample:
            self.assertEqual(D.score(p, D.gold(p)), 1, p["id"])
            self.assertEqual(D.score(p, D.broken(p)), 0, p["id"])
            self.assertEqual(D.score(p, ""), 0, p["id"])

    def test_scorer_rejects_malformed_output(self):
        math = next(p for p in self.probs if p["family"] == "math")
        self.assertEqual(D.score(math, "ANSWER: x"), 0)
        self.assertEqual(D.score(math, "the answer is %d" % math["answer"]["int"]), 0)  # no ANSWER: line
        struct = next(p for p in self.probs if p["family"] == "struct")
        self.assertEqual(D.score(struct, "```json\n[]\n```"), 0)
        self.assertEqual(D.score(struct, "{"), 0)

    def test_code_harness_kills_timeouts(self):
        # The harness sets rlimits only (RLIMIT_NPROC does not bind for root); it is not a network sandbox.
        code = next(p for p in self.probs if p["family"] == "code")
        self.assertFalse(D.run_code("def solve(*a):\n    while True:\n        pass\n", code["answer"]["tests"], timeout=2))

    def test_contract_tolerances_are_unchanged(self):
        tol = self.contract["tolerances"]
        self.assertEqual(tol["fp32_impl_rel"], 1e-3)
        self.assertEqual(tol["fd_lo"], 0.97)
        self.assertEqual(tol["checkpoint_rel"], 1e-6)


if __name__ == "__main__":
    unittest.main()

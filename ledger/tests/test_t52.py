"""T52 LPW00 / LPW01 tools: the problem set is the frozen one and the scorer separates right from wrong (CPU, stdlib)."""
import hashlib
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

T52 = Path(__file__).resolve().parents[1] / "tools" / "t52"
sys.path.insert(0, str(T52))

import lpw_data as D  # noqa: E402
import lpw_data2 as D2  # noqa: E402
import sandbox  # noqa: E402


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


class T52Data2(unittest.TestCase):
    """LPW00 data contract (train / dev / screen). Executes only our own reference code, never model output."""

    @classmethod
    def setUpClass(cls):
        cls.data = D2.build_all()
        cls.contract = json.loads((T52 / "data_contract.json").read_text())
        cls.all = [p for s in D2.SPLITS for p in cls.data[s]]

    def test_pool_is_the_frozen_one(self):
        got = hashlib.sha256(json.dumps(self.data, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
        self.assertEqual(got, self.contract["build_sha256"])
        self.assertEqual({s: len(v) for s, v in self.data.items()}, self.contract["splits"])
        for f, q in self.contract["quota_train_dev_screen"].items():
            self.assertEqual([sum(p["family"] == f for p in self.data[s]) for s in D2.SPLITS], q)

    def test_groups_and_prompts_do_not_cross_splits(self):
        self.assertEqual(len({p["prompt"] for p in self.all}), len(self.all))
        for f in D2.QUOTA:
            g = [{p["sig"] for p in self.data[s] if p["family"] == f} for s in D2.SPLITS]
            self.assertFalse(g[0] & g[1] or g[0] & g[2] or g[1] & g[2], f)
        old = {p["prompt"] for p in D.build()}
        self.assertFalse(old & {p["prompt"] for p in self.all})

    def test_every_code_step_matters(self):
        for p in self.all:
            if p["family"] == "code":
                a = p["answer"]
                ops = [(o, tuple(q)) for o, q in a["ops"]]
                for i in range(len(ops)):
                    n = sum(D2.interp(ops[:i] + ops[i + 1:], a["agg"], t["args"]) != t["want"] for t in a["tests"])
                    self.assertGreaterEqual(n, 2, p["id"])

    def test_text_derived_keys(self):
        for p in self.all:
            if p["family"] == "struct":
                self.assertEqual(D2.struct_derive(p["sig"], p["prompt"]), p["answer"]["json"], p["id"])
            if p["family"] == "retr":
                q = p["prompt"].rsplit("\n\n", 1)[0]
                self.assertEqual(D2.retr_derive(p["sig"], q), {k: p["answer"][k] for k in ("answer", "cite")}, p["id"])

    def test_sandbox_refuses_root(self):
        with mock.patch("os.geteuid", return_value=0), mock.patch("subprocess.Popen") as popen:
            with self.assertRaises(SystemExit):
                sandbox.run({"s.py": "print(1)"}, ["/usr/bin/python3", "/work/s.py"])
            popen.assert_not_called()


if __name__ == "__main__":
    unittest.main()

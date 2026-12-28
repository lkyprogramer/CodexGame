import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


class PreflightTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root / "set.jsonl"
        self.arms = [self.root / name for name in
                     ("1.A.jsonl", "2.B.jsonl", "3.B.jsonl", "4.A.jsonl")]
        frozen = [dict(i=i, task=t, k=k, prompt=40, out=8, other_s=2,
                       path="/v1/chat/completions", body={"content": "PRIVATE"})
                  for i, (t, k) in enumerate([("PRIVATE", 0), ("PRIVATE", 1), ("b", 0)])]
        self.write(self.source, frozen)
        self.frozen = frozen
        self.rows = [dict(i=x["i"], task=x["task"], status=200, s=1, first_s=None,
                          out=8, want=8, cached=10) for x in frozen]
        for path in self.arms:
            self.write(path, self.rows)

    def write(self, path, rows):
        path.write_text("".join(json.dumps(r) + "\n" for r in rows))

    def check(self, passed, *args):
        result = subprocess.run([sys.executable, "-IB", Path(__file__).with_name("tb_preflight.py"),
                                 *args], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0 if passed else 1, result.stderr)
        self.assertNotIn("PRIVATE", result.stdout + result.stderr)
        return json.loads(result.stdout)

    def replay(self, passed):
        return self.check(passed, "replay", self.source, self.root)

    def test_complete(self):
        for path in self.arms[1:3]:
            self.write(path, [dict(x, s=.8, cached=None) for x in self.rows])
        report = self.replay(True)
        self.assertAlmostEqual(report["b_over_a"], .8)
        self.assertEqual(report["cache_missing"], [0, 3, 3, 0])
        self.write(self.arms[3], [dict(x, cached=11) for x in self.rows])
        self.assertEqual(self.replay(True)["cache_changed_vs_first"], [0, 0, 0, 3])

    def test_invalid(self):
        for rows in ([], self.rows[:-1], self.rows[::-1], self.rows + self.rows,
                     [self.rows[0], *self.rows[:2]]):
            self.write(self.arms[0], rows)
            self.assertNotIn("b_over_a", self.replay(False))
        for patch in (dict(task="wrong"), dict(status=500), dict(out=7), dict(want=7),
                      dict(out=7, want=7), dict(s=True), dict(s=0), dict(s=-1),
                      dict(s=float("nan")), dict(s=float("inf")), dict(first_s=2)):
            with self.subTest(patch=patch):
                self.write(self.arms[0], [dict(self.rows[0], **patch), *self.rows[1:]])
                self.replay(False)

    def test_alias(self):
        self.arms[2].unlink()
        self.arms[2].symlink_to(self.arms[0])
        self.replay(False)

    def test_frozen_set(self):
        for patch in (dict(k=0), dict(k=3), dict(other_s=3),
                      dict(other_s=-1), dict(other_s=float("nan"))):
            with self.subTest(patch=patch):
                self.write(self.source, [self.frozen[0], dict(self.frozen[1], **patch),
                                         self.frozen[2]])
                self.assertEqual(self.replay(False)["status"], "FAIL")
        del self.frozen[0]["other_s"]
        self.write(self.source, self.frozen)
        self.replay(False)

    def test_self_comparison(self):
        for path in self.arms[2:]:
            self.write(path, [dict(x, s=1.02) for x in self.rows])
            blocked = self.replay(False)
            self.assertEqual(blocked["status"], "BLOCKED")
            self.assertNotIn("b_over_a", blocked)
            self.write(path, self.rows)

    def test_real(self):
        suite = self.root / "v1.json"
        suite.write_text(json.dumps({"suite": "tb1", "tasks": [{"task": "PRIVATE"}]}))
        keys = [dict(arm="qwen", think="high", rep=i, task="PRIVATE") for i in (1, 2)]
        runs = [dict(k, timeout=False, t0=i * 2, t1=i * 2 + 1) for i, k in enumerate(keys)]
        grades = [dict(k, ok=True) for k in keys]
        self.write(self.root / "runs.jsonl", runs)
        self.write(self.root / "grades.jsonl", grades)
        args = ("real", suite, self.root, "1", "2")
        self.check(True, *args)
        for rows in (runs[:1], runs + runs, [dict(keys[0], timeout=False), runs[1]],
                     [dict(runs[0], t1=0), runs[1]], [dict(runs[0], t0=True), runs[1]],
                     [dict(runs[0], t1=float("inf")), runs[1]], [dict(runs[0], t1=2.5), runs[1]],
                     [dict(runs[0], think="low"), runs[1]], [dict(runs[0], arm="b"), runs[1]]):
            self.write(self.root / "runs.jsonl", rows)
            self.check(False, *args)
        self.write(self.root / "runs.jsonl", [dict(runs[0], timeout=True), runs[1]])
        self.assertEqual(self.check(False, *args)["status"], "BLOCKED")
        self.write(self.root / "grades.jsonl", [dict(grades[0], ok=False), grades[1]])
        report = self.check(True, *args)
        self.assertEqual((report["timeouts"], report["solved"]), (1, 1))
        for bad in (grades[:1], grades + grades, [dict(grades[0], ok=1), grades[1]]):
            self.write(self.root / "grades.jsonl", bad)
            self.assertEqual(self.check(False, *args)["status"], "FAIL")


if __name__ == "__main__":
    unittest.main()

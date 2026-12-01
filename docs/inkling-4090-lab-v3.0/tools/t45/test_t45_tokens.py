from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest

from t45_tokens import BUDGET, CONFIGS, check_archive, check_group, check_sampling_archive

HERE = Path(__file__).parent


class NaturalTokensTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / "p00.ids").write_text("59 60")
        self.valid = list(range(1, BUDGET + 1))
        for config, k in CONFIGS.items():
            self.logs(config, self.valid, self.valid)
            (self.root / f"p00.{config}.rounds.jsonl").write_text(
                "\n".join(json.dumps({"pos": pos, "k": k, "acc": 0, "ms": 0.5})
                          for pos in range(2, 2 + BUDGET - 1)))

    def logs(self, config, speculative, plain):
        (self.root / f"p00.{config}.txt").write_text(
            f"spec tokens: {speculative}\nplain tokens: {plain}\n"
            "spec output equals plain greedy for the first 256 / 256 tokens\n")

    def test_reject_then_continue_exact(self):
        with redirect_stdout(io.StringIO()):
            check_group(self.root, "p00")

    def test_only_verify_token_changed_even_if_summary_unchanged(self):
        changed = list(self.valid)
        changed[103] += 1
        self.logs("k1", changed, self.valid)
        with self.assertRaisesRegex(ValueError, "generated offset 103"):
            check_group(self.root, "p00")

    def test_short_output_and_missing_rounds(self):
        self.logs("k1", self.valid[:-1], self.valid)
        with self.assertRaisesRegex(ValueError, "requires 256"):
            check_group(self.root, "p00")
        self.logs("k1", self.valid, self.valid)
        log = self.root / "p00.k1.rounds.jsonl"
        log.write_text("\n".join(log.read_text().splitlines()[:-1]))
        with self.assertRaisesRegex(ValueError, "missing natural rounds"):
            check_group(self.root, "p00")

    def test_archives(self):
        check_archive(HERE / "results/t45_sha.txt")
        check_sampling_archive(HERE.parent / "t50/results/t50.txt")


if __name__ == "__main__":
    unittest.main()

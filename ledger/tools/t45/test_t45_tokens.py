from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest

from t45_tokens import BUDGET, CONFIGS, PAIRED_DRAFTS, check_archive, check_draft_pair, check_group, check_sampling_archive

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


class PairedDraftTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / "p00.ids").write_text("59 60")

    def trace(self, draft, arm, accepts=True):
        stem = self.root / f"p00.{draft}.{arm}"
        generated = list(range(1, BUDGET + 1))
        Path(f"{stem}.txt").write_text(f"spec tokens: {generated}\nplain tokens: {generated}\n")
        k = PAIRED_DRAFTS[draft]
        pos = 2
        rounds = []
        while pos < BUDGET + 1:
            acc = int(accepts and pos != 2 and pos < BUDGET)
            emitted = list(range(pos, pos + acc + 1))
            proposed = emitted[:acc] + list(range(1000, 1000 + k - acc))
            rounds.append(dict(pos=pos, next_pos=pos + acc + 1, anchor=pos - 1,
                               k=k, acc=acc, proposed=proposed, emitted=emitted, ms=0.5))
            pos += acc + 1
        return rounds

    def write_rounds(self, draft, arm, rounds):
        path = self.root / f"p00.{draft}.{arm}.rounds.jsonl"
        path.write_text("\n".join(map(json.dumps, rounds)))

    def test_matches_both_drafts_with_continuation_after_rejection(self):
        for draft in PAIRED_DRAFTS:
            for arm in ("baseline", "candidate"):
                self.write_rounds(draft, arm, self.trace(draft, arm))
            with redirect_stdout(io.StringIO()):
                self.assertTrue(check_draft_pair(self.root, "p00", draft))

    def test_identical_final_tokens_with_all_drafts_rejected_fails(self):
        for draft in PAIRED_DRAFTS:
            for arm in ("baseline", "candidate"):
                self.write_rounds(draft, arm, self.trace(draft, arm, accepts=False))
            with self.assertRaisesRegex(ValueError, "no draft token was accepted"):
                check_draft_pair(self.root, "p00", draft)

    def test_changed_rejected_proposal_fails_with_identical_final_tokens(self):
        draft = "dflash2"
        self.write_rounds(draft, "baseline", self.trace(draft, "baseline"))
        candidate = self.trace(draft, "candidate")
        candidate[1]["proposed"][-1] += 100
        self.write_rounds(draft, "candidate", candidate)
        with self.assertRaisesRegex(ValueError, "round 2: baseline .* differs"):
            check_draft_pair(self.root, "p00", draft)

    def test_invalid_device_commit_boundary_fails(self):
        draft = "dspark"
        self.write_rounds(draft, "baseline", self.trace(draft, "baseline"))
        candidate = self.trace(draft, "candidate")
        candidate[1]["next_pos"] += 1
        self.write_rounds(draft, "candidate", candidate)
        with self.assertRaisesRegex(ValueError, "round 2: invalid verify or device commit boundary"):
            check_draft_pair(self.root, "p00", draft)


if __name__ == "__main__":
    unittest.main()

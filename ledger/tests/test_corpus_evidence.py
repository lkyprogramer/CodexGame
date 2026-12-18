import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


TOOL = Path(__file__).resolve().parents[1] / "tools/corpus_evidence.py"


class CorpusPublicationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / "source"
        (self.source / "papers").mkdir(parents=True)
        (self.source / "papers/arxiv_index.json").write_text("[]")
        self.package = self.root / "lab"
        self.published = self.package / "research/corpus"
        self.published.mkdir(parents=True)
        (self.published / "replay-inputs.txt").write_text("")
        self.add_batch("first")
        self.check(0, "--sync-from", self.source)

    def add_batch(self, name):
        path = self.source / "snapshots" / name
        path.mkdir(parents=True)
        receipt = path / "number.json"
        receipt.write_text('{"value":2}')
        sha = hashlib.sha256(receipt.read_bytes()).hexdigest()
        (path / "manifest.json").write_text(json.dumps({"receipts": [{"file": receipt.name, "sha256": sha}]}))

    def check(self, status, *args):
        result = subprocess.run([sys.executable, "-IB", TOOL, "--package", self.package, *args],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, status, result.stderr)
        return result.stderr

    def test_new_batch_requires_publication(self):
        self.add_batch("second")
        self.assertIn("second/number.json", self.check(1, "--compare-with", self.source))
        self.check(0, "--sync-from", self.source)
        self.check(0, "--compare-with", self.source)

    def test_changed_source_rejected_before_copy(self):
        path = Path("snapshots/first/number.json")
        (self.source / path).write_text('{"value":3}')
        self.assertIn("SHA-256 differs", self.check(1, "--sync-from", self.source))
        self.assertEqual((self.published / path).read_text(), '{"value":2}')

    def test_missing_receipt_and_unregistered_one_are_reported(self):
        directory = self.published / "snapshots/first"
        (directory / "number.json").unlink()
        self.assertIn("number.json", self.check(1))
        self.check(0, "--sync-from", self.source)
        (directory / "new.json").write_text("{}")
        self.assertIn("Unregistered receipt", self.check(1))

    def test_report_link_requires_a_shared_target(self):
        report = self.root / "Inkling_4090_Fixture.md"
        report.write_text("[receipt](../../inkling-4090-research-corpus/snapshots/date/result.json)")
        self.assertIn("escapes the report repository", self.check(1))
        report.write_text("[receipt](lab/research/corpus/snapshots/first/missing.json)")
        self.assertIn("missing published evidence", self.check(1))

import json
from pathlib import Path
import unittest

from t45_freeze import DOCUMENT_NAMES, prepare


class FreezeTest(unittest.TestCase):
    def test_retained_archive_covers_real_query_and_ring_positions(self):
        archive = Path(__file__).parent.parent / "t20/results/bseq/ref.json"
        manifest, metadata = prepare(archive.read_bytes(), "archive-b", 7, 512)
        self.assertEqual(metadata["raw_token_counts"], [160] * 16)
        self.assertEqual(metadata["swa_ring_rows"], 1536)
        self.assertEqual(metadata["required_query_positions"], [63, 64, 65, 1023, 1024, 1025, 1535, 1536, 1537, 2047, 2048, 2049])
        for case in manifest.splitlines():
            _, requested, ids = case.split("\t")
            self.assertEqual(len(ids.split()) - int(requested.split(",")[-1]), 8)

    def test_real_document_contract_checks_identity_and_length(self):
        records = [{"case": i, "src": doc, "ids": [1] * 4097} for i, doc in enumerate(DOCUMENT_NAMES)]
        _, metadata = prepare(json.dumps(records), "documents", 7, 2048)
        self.assertEqual(metadata["swa_ring_rows"], 3072)
        self.assertIn(3072, metadata["required_query_positions"])
        records[0]["ids"].pop()
        with self.assertRaisesRegex(ValueError, "4097"):
            prepare(json.dumps(records), "documents", 7, 2048)
        records[0]["case"] = 1
        with self.assertRaisesRegex(ValueError, "frozen case order"):
            prepare(json.dumps(records), "documents", 7, 2048)


if __name__ == "__main__":
    unittest.main()

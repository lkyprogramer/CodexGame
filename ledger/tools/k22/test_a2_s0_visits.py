import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import a2_s0_visits as V  # noqa: E402


def form(kl, err):
    return {"kl_per_head": [kl] * 24, "out_rel_per_head": [err] * 24}


class Visits(unittest.TestCase):
    def test_ratios_per_visit(self):
        with tempfile.TemporaryDirectory() as o:
            (Path(o) / "trace").mkdir()
            recs = []
            for v, layer in ((5, 5), (11, 11)):
                q = {"forms": {"kv8": form(1e-4, 1e-3), "i8": form(2e-4 if v == 5 else 1e-4, 1e-3), "i8s": form(1e-4, 1e-3), "f8": form(4e-4, 2e-3)}}
                recs.append({"len": 32768, "visit": v, "layer": layer, "pass": 0, "attn": {"qk_sim": q}})
            recs.append({"len": 32768, "visit": 6, "layer": 6, "attn": {}})
            (Path(o) / "trace" / "trace.jsonl").write_text("".join(json.dumps(r) + "\n" for r in recs))
            out = V.table(o)
        self.assertEqual(len(out), 2)
        self.assertIn("visit  5 layer  5", out[0])
        self.assertIn("i8 KL 2.00x err 1.00x", out[0])
        self.assertIn("i8 KL 1.00x", out[1])
        self.assertIn("f8 KL 4.00x err 2.00x", out[1])


if __name__ == "__main__":
    unittest.main()

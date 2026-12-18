"""T63-A: frozen case lists, receipts and the checks that reject incomplete or altered ones."""
import importlib
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

PKG = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PKG / "tools" / "t63"))
import lab


class T63(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def fresh(self, recipe, name="r"):
        plan, run = self.tmp / (name + "p"), self.tmp / (name + "r")
        self.assertEqual(lab.main(["plan", recipe, str(plan)]), 0)
        self.assertEqual(lab.main(["run", str(plan), str(run)]), 0)
        return plan, run

    def rewrite(self, run, edit):
        path = run / "positions.jsonl"
        rows = [json.loads(l) for l in path.read_text().splitlines()]
        edit(rows)
        path.write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in rows))
        # refresh the evidence, so that only the content change can be what is rejected
        (run / "evidence.sha256").write_text("".join(
            "%s  %s\n" % (lab.sha((run / f).read_bytes()), f) for f in lab.RUN_FILES))

    def test_t62_case_inventory_and_receipt(self):
        plan_dir, run_dir = self.fresh("t62")
        plan = json.loads((plan_dir / "plan.json").read_text())
        kinds = [c["id"].split("/")[0] for c in plan["cases"]]
        self.assertEqual(kinds.count("base"), 237)           # distinct inputs, not the 269 executions
        self.assertEqual(kinds.count("extra_chunk"), 6)
        self.assertEqual((kinds.count("stress"), kinds.count("over_skip")), (72, 72))
        self.assertEqual((kinds.count("tight_rule"), kinds.count("tight_extra")), (9, 9))
        self.assertEqual(plan["n_controls"], 6 + 72 + 9 + 1)  # + the real configuration's one-chunk control
        self.assertEqual(lab.verify(plan_dir, run_dir), [])
        self.assertEqual(json.loads((run_dir / "metrics.json").read_text())["counts"]["controls_caught"], 88)

    def test_missing_case_replaced_by_a_copy_is_rejected(self):
        plan_dir, run_dir = self.fresh("t62")
        self.rewrite(run_dir, lambda rows: rows.__setitem__(0, dict(rows[1])))
        problems = " ".join(lab.verify(plan_dir, run_dir))
        self.assertIn("duplicate row", problems)
        self.assertIn("missing cases", problems)

    def test_control_that_did_not_fail_is_rejected(self):
        plan_dir, run_dir = self.fresh("t62")

        def pass_control(rows):
            rows[next(i for i, r in enumerate(rows) if r["id"].startswith("over_skip/"))]["outcome"] = "pass"
        self.rewrite(run_dir, pass_control)
        self.assertIn("negative control did not fail", " ".join(lab.verify(plan_dir, run_dir)))

    def test_failed_case_is_rejected_and_the_verdict_would_be_fail(self):
        plan_dir, run_dir = self.fresh("t62")

        def fail_case(rows):
            rows[next(i for i, r in enumerate(rows) if r["id"].startswith("base/"))]["outcome"] = "fail"
        self.rewrite(run_dir, fail_case)
        self.assertIn("case failed", " ".join(lab.verify(plan_dir, run_dir)))

    def test_changed_file_hash_and_missing_file_are_rejected(self):
        plan_dir, run_dir = self.fresh("t62")
        (run_dir / "stdout.log").write_text("edited")
        self.assertIn("hash mismatch stdout.log", lab.verify(plan_dir, run_dir))
        os.remove(run_dir / "stdout.log")
        self.assertIn("missing file stdout.log", lab.verify(plan_dir, run_dir))

    def test_changed_input_hash_is_rejected(self):
        plan_dir, run_dir = self.fresh("t62")
        self.rewrite(run_dir, lambda rows: rows[3].__setitem__("input_sha256", "0" * 64))
        self.assertIn("input hash differs", " ".join(lab.verify(plan_dir, run_dir)))

    def test_changed_tool_blobs_are_rejected(self):
        plan_dir, run_dir = self.fresh("t62")
        plan_path = plan_dir / "plan.json"
        plan = json.loads(plan_path.read_text())
        plan["blobs"]["t62/oracle.py"] = "0" * 64
        body = {k: v for k, v in plan.items() if k != "plan_id"}
        plan["plan_id"] = lab.sha(lab.canon(body))
        plan_path.write_text(json.dumps(plan))
        run = json.loads((run_dir / "run.json").read_text())
        run["plan_id"] = plan["plan_id"]
        (run_dir / "run.json").write_text(json.dumps(run, indent=1, sort_keys=True) + "\n")
        (run_dir / "evidence.sha256").write_text("".join(
            "%s  %s\n" % (lab.sha((run_dir / f).read_bytes()), f) for f in lab.RUN_FILES))
        self.assertIn("tool files changed", " ".join(lab.verify(plan_dir, run_dir)))

    def replan(self, plan_dir, run_dir, change):
        """Edit the plan, then refresh plan_id, run.json and evidence so that only the edit is wrong."""
        path = plan_dir / "plan.json"
        plan = json.loads(path.read_text())
        change(plan)
        body = {k: v for k, v in plan.items() if k != "plan_id"}
        plan["plan_id"] = lab.sha(lab.canon(body))
        path.write_text(json.dumps(plan))
        run = json.loads((run_dir / "run.json").read_text())
        run["plan_id"] = plan["plan_id"]
        (run_dir / "run.json").write_text(json.dumps(run, indent=1, sort_keys=True) + "\n")
        self.refresh(run_dir)

    def refresh(self, run_dir):
        (run_dir / "evidence.sha256").write_text("".join(
            "%s  %s\n" % (lab.sha((run_dir / f).read_bytes()), f) for f in lab.RUN_FILES))

    def test_plan_that_drops_a_case_is_rejected_by_verify_and_run(self):
        plan_dir, run_dir = self.fresh("t62")

        def drop(plan):
            victim = next(i for i, c in enumerate(plan["cases"]) if c["id"].startswith("base/"))
            del plan["cases"][victim]
            plan["n_cases"] -= 1
            self.rewrite_rows(run_dir, victim)
        self.replan(plan_dir, run_dir, drop)
        self.assertIn("plan differs from the cases", " ".join(lab.verify(plan_dir, run_dir)))
        self.assertEqual(lab.main(["run", str(plan_dir), str(self.tmp / "again")]), 2)

    def rewrite_rows(self, run_dir, drop_index):
        path = run_dir / "positions.jsonl"
        rows = path.read_text().splitlines()
        del rows[drop_index]
        path.write_text("\n".join(rows) + "\n")

    def test_plan_with_a_repeated_id_is_rejected(self):
        plan_dir, run_dir = self.fresh("t62")
        self.replan(plan_dir, run_dir, lambda plan: plan["cases"].append(dict(plan["cases"][0])))
        self.assertIn("plan repeats a case id", " ".join(lab.verify(plan_dir, run_dir)))

    def test_plan_with_no_controls_is_rejected_by_verify(self):
        plan_dir, run_dir = self.fresh("t62")

        def drop(plan):
            plan["cases"] = [c for c in plan["cases"] if not c["control"]]
            plan["n_cases"], plan["n_controls"] = len(plan["cases"]), 0
        self.replan(plan_dir, run_dir, drop)
        self.assertIn("plan has no negative control", " ".join(lab.verify(plan_dir, run_dir)))

    def test_unexpected_case_and_metrics_mismatch_are_rejected(self):
        plan_dir, run_dir = self.fresh("t62")
        path = run_dir / "positions.jsonl"
        rows = path.read_text().splitlines()
        extra = dict(json.loads(rows[0]), id="base/extra")
        path.write_text("\n".join(rows + [json.dumps(extra, sort_keys=True)]) + "\n")
        self.refresh(run_dir)
        self.assertIn("unexpected cases", " ".join(lab.verify(plan_dir, run_dir)))
        plan_dir, run_dir = self.fresh("t62", "m")
        metrics = json.loads((run_dir / "metrics.json").read_text())
        metrics["counts"]["pass"] += 1
        (run_dir / "metrics.json").write_text(json.dumps(metrics, indent=1, sort_keys=True) + "\n")
        self.refresh(run_dir)
        self.assertIn("metrics.json does not match", " ".join(lab.verify(plan_dir, run_dir)))

    def test_archived_receipts_match_the_current_recipes(self):
        base = PKG / "tools" / "t63" / "results"
        for recipe in ("t62", "t53"):
            self.assertEqual(lab.verify(base / recipe / "plan", base / recipe / "run"), [], recipe)

    def test_t53_registers_prefill_and_fill_receipts(self):
        plan = lab.make_plan("t53")
        ids = [c["id"] for c in plan["cases"]]
        count = lambda prefix: sum(i.startswith(prefix) for i in ids)
        self.assertEqual((count("matrix/"), count("fill/"), count("kv8/"), count("prefill/"), count("rows/")),
                         (96, 6, 18, 18, 6))
        self.assertEqual((count("pf/"), count("t21/"), count("fill_t21/")), (39 + 3, 6, 6))
        self.assertEqual(plan["n_controls"], 10)

    def test_plan_without_controls_is_refused(self):
        recipe = importlib.import_module("recipe_t62")
        original = recipe.cases
        try:
            recipe.cases = lambda: [c for c in original() if not c["control"]]
            with self.assertRaises(ValueError):
                lab.make_plan("t62")
        finally:
            recipe.cases = original

    def test_replay_matches_and_detects_a_difference(self):
        plan_dir, run_dir = self.fresh("t62")
        self.assertEqual(lab.main(["replay", str(plan_dir), str(run_dir), str(self.tmp / "n")]), 0)
        self.rewrite(run_dir, lambda rows: rows[0].__setitem__("outcome", "fail"))
        self.assertEqual(lab.main(["replay", str(plan_dir), str(run_dir), str(self.tmp / "n2")]), 1)

    def test_plan_directory_is_never_overwritten(self):
        plan_dir, _ = self.fresh("t62")
        self.assertEqual(lab.main(["plan", "t62", str(plan_dir)]), 2)

    def test_t53_medians_match_the_ledger(self):
        plan_dir, run_dir = self.fresh("t53", "t")
        self.assertEqual(lab.verify(plan_dir, run_dir), [])
        s = json.loads((run_dir / "metrics.json").read_text())["summary"]
        ledger = {"matrix/cur/plain/1000": 147.7, "matrix/old/plain/1000": 146.7, "matrix/cur/plain/32768": 125.9,
                  "matrix/cur/plain/65536": 110.1, "matrix/cur/plain/204800": 84.5, "matrix/cur/dflash2/1000": 418.3,
                  "matrix/old/dflash2/1000": 411.5, "matrix/cur/dflash2/32768": 202.8, "matrix/cur/dspark/1000": 356.1,
                  "matrix/old/dspark/204800": 137.5, "fill/cur/dspark/130944": 117.9}
        for k, v in ledger.items():
            self.assertEqual(s[k]["median_tps"], v, k)
        self.assertLessEqual(max(v["spread"] for k, v in s.items() if k.startswith("matrix/")), 0.0068)


if __name__ == "__main__":
    unittest.main()

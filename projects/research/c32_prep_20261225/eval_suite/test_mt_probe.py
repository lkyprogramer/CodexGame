#!/usr/bin/env python3
"""Unit tests for mt_probe_v1 generator, frozen artifacts, and sandboxed scorer."""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

SUITE_DIR = Path(__file__).resolve().parent
if str(SUITE_DIR) not in sys.path:
    sys.path.insert(0, str(SUITE_DIR))

import make_mt_probe  # noqa: E402
import score_mt_probe  # noqa: E402


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _serialize_rows(rows: list[dict]) -> bytes:
    return ("\n".join(json.dumps(r, ensure_ascii=False, sort_keys=False) for r in rows) + "\n").encode("utf-8")


def _extract_jt_records(prompt: str) -> list[dict]:
    section = prompt.split("Records:\n", 1)[1].split("\n\nOutput:\n", 1)[0]
    return [json.loads(line) for line in section.strip().splitlines()]


class TestMtProbeArtifactsAndInvariants(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.dev_path = SUITE_DIR / "mt_dev.jsonl"
        cls.pilot_path = SUITE_DIR / "mt_pilot.jsonl"
        cls.sha_path = SUITE_DIR / "mt_data.sha256"
        cls.dev_rows = score_mt_probe.load_jsonl(cls.dev_path)
        cls.pilot_rows = score_mt_probe.load_jsonl(cls.pilot_path)

    def test_byte_reproducible_and_sha_matches(self) -> None:
        expected_hashes: dict[str, str] = {}
        for line in self.sha_path.read_text(encoding="utf-8").strip().splitlines():
            digest, fname = line.split()
            expected_hashes[fname] = digest

        self.assertEqual(set(expected_hashes.keys()), {"mt_dev.jsonl", "mt_pilot.jsonl"})
        self.assertEqual(_sha256_file(self.dev_path), expected_hashes["mt_dev.jsonl"])
        self.assertEqual(_sha256_file(self.pilot_path), expected_hashes["mt_pilot.jsonl"])

        regen_dev = _serialize_rows(make_mt_probe.generate_split("dev"))
        regen_pilot = _serialize_rows(make_mt_probe.generate_split("pilot"))
        self.assertEqual(regen_dev, self.dev_path.read_bytes())
        self.assertEqual(regen_pilot, self.pilot_path.read_bytes())

    def test_split_counts_and_required_schema(self) -> None:
        required_keys = {
            "case_id",
            "world_id",
            "split",
            "variant",
            "domain",
            "template_id",
            "prompt_completion",
            "prompt_chat",
            "reference_output",
            "oracle_spec",
            "max_new_tokens",
        }
        for name, rows, exp_total, exp_per_dom in [
            ("dev", self.dev_rows, 48, 16),
            ("pilot", self.pilot_rows, 96, 32),
        ]:
            self.assertEqual(len(rows), exp_total, name)
            dom_counts: dict[str, int] = {}
            world_variants: dict[str, set[str]] = {}
            for r in rows:
                self.assertTrue(required_keys.issubset(r.keys()), f"Missing keys in {r['case_id']}")
                self.assertIn(r["variant"], {"orig", "cf"})
                self.assertIn(r["max_new_tokens"], {256, 384})
                dom_counts[r["domain"]] = dom_counts.get(r["domain"], 0) + 1
                world_variants.setdefault(r["world_id"], set()).add(r["variant"])
            self.assertEqual(
                dom_counts,
                {"json_transform": exp_per_dom, "graph_path": exp_per_dom, "code_patch": exp_per_dom},
            )
            self.assertTrue(all(vs == {"orig", "cf"} for vs in world_variants.values()))

    def test_domain_structural_invariants(self) -> None:
        for rows in (self.dev_rows, self.pilot_rows):
            by_world: dict[str, dict[str, dict]] = {}
            for r in rows:
                by_world.setdefault(r["world_id"], {})[r["variant"]] = r

            for wid, pair in by_world.items():
                orig, cf = pair["orig"], pair["cf"]
                dom = orig["domain"]
                if dom == "json_transform":
                    recs = _extract_jt_records(orig["prompt_completion"])
                    self.assertTrue(7 <= len(recs) <= 10, wid)
                    ea = orig["oracle_spec"]["expected"]
                    eb = cf["oracle_spec"]["expected"]
                    for ans in (ea, eb):
                        self.assertTrue(2 <= ans["count"] <= 4, wid)
                        self.assertLess(ans["sum"], 100, wid)
                    self.assertNotEqual(ea["ids"], eb["ids"], wid)
                    self.assertNotEqual(ea["count"], eb["count"], wid)
                    self.assertNotEqual(ea["sum"], eb["sum"], wid)
                    self.assertNotEqual(ea["max_id"], eb["max_id"], wid)
                elif dom == "graph_path":
                    for item in (orig, cf):
                        sp = item["oracle_spec"]
                        edges = sp["edges"]
                        self.assertTrue(16 <= len(edges) <= 24, wid)
                        self.assertIn(len(sp["sinks"]), {3, 4}, wid)
                        self.assertIn(sp["expected_hops"], {4, 5, 6}, wid)
                        paths = make_mt_probe._all_paths_to_sinks(edges, sp["start"])
                        self.assertEqual(len(paths), 1, wid)
                        self.assertEqual(paths[0], sp["expected_path"], wid)
                    self.assertNotEqual(
                        orig["oracle_spec"]["expected_path"][-1],
                        cf["oracle_spec"]["expected_path"][-1],
                        wid,
                    )
                    self.assertNotEqual(
                        orig["oracle_spec"]["expected_terminal_tag"],
                        cf["oracle_spec"]["expected_terminal_tag"],
                        wid,
                    )
                elif dom == "code_patch":
                    self.assertGreaterEqual(len(orig["oracle_spec"]["tests"]), 6, wid)
                    self.assertGreaterEqual(len(cf["oracle_spec"]["tests"]), 6, wid)

    def test_strict_disjointness_dev_vs_pilot(self) -> None:
        dev_templates = {r["template_id"] for r in self.dev_rows}
        pilot_templates = {r["template_id"] for r in self.pilot_rows}
        self.assertEqual(dev_templates & pilot_templates, set())

        # code_patch family and function names
        dev_cp_fams = {r["oracle_spec"]["family"] for r in self.dev_rows if r["domain"] == "code_patch"}
        pilot_cp_fams = {r["oracle_spec"]["family"] for r in self.pilot_rows if r["domain"] == "code_patch"}
        dev_cp_fns = {r["oracle_spec"]["fn_name"] for r in self.dev_rows if r["domain"] == "code_patch"}
        pilot_cp_fns = {r["oracle_spec"]["fn_name"] for r in self.pilot_rows if r["domain"] == "code_patch"}
        self.assertEqual(len(dev_cp_fams), 8)
        self.assertEqual(len(pilot_cp_fams), 16)
        self.assertEqual(dev_cp_fams & pilot_cp_fams, set())
        self.assertEqual(dev_cp_fns & pilot_cp_fns, set())

        # json_transform IDs, prefixes, and non-id/score keys/values
        def jt_sets(rows: list[dict]) -> tuple[set[str], set[str], set[str], set[str]]:
            ids: set[str] = set()
            prefixes: set[str] = set()
            attrs: set[str] = set()
            cats: set[str] = set()
            for r in rows:
                if r["domain"] != "json_transform":
                    continue
                for rec in _extract_jt_records(r["prompt_completion"]):
                    rid = rec["id"]
                    ids.add(rid)
                    prefixes.add(re.sub(r"\d+$", "", rid))
                    for k, v in rec.items():
                        if k not in ("id", "score"):
                            attrs.add(k)
                            if isinstance(v, str):
                                cats.add(v)
            return ids, prefixes, attrs, cats

        d_ids, d_pre, d_attr, d_cat = jt_sets(self.dev_rows)
        p_ids, p_pre, p_attr, p_cat = jt_sets(self.pilot_rows)
        self.assertEqual(d_ids & p_ids, set())
        self.assertEqual(d_pre & p_pre, set())
        self.assertEqual(d_attr & p_attr, set())
        self.assertEqual(d_cat & p_cat, set())

        # graph_path nodes and prefixes
        def gp_sets(rows: list[dict]) -> tuple[set[str], set[str]]:
            nodes: set[str] = set()
            prefixes: set[str] = set()
            for r in rows:
                if r["domain"] != "graph_path":
                    continue
                for n in r["oracle_spec"]["node_tags"]:
                    nodes.add(n)
                    prefixes.add(re.sub(r"\d+$", "", n))
            return nodes, prefixes

        d_nodes, d_gpre = gp_sets(self.dev_rows)
        p_nodes, p_gpre = gp_sets(self.pilot_rows)
        self.assertEqual(d_nodes & p_nodes, set())
        self.assertEqual(d_gpre & p_gpre, set())

    def test_reference_outputs_score_100_percent(self) -> None:
        dev_preds = {r["case_id"]: (r["reference_output"], "stop") for r in self.dev_rows}
        pilot_preds = {r["case_id"]: (r["reference_output"], "stop") for r in self.pilot_rows}

        dev_rep = score_mt_probe.score_dataset(self.dev_rows, dev_preds)
        pilot_rep = score_mt_probe.score_dataset(self.pilot_rows, pilot_preds)

        self.assertEqual(dev_rep["pass_count"], 48)
        self.assertEqual(dev_rep["world_both_correct_count"], 24)
        self.assertEqual(dev_rep["macro_task_success"], 1.0)
        self.assertEqual(pilot_rep["pass_count"], 96)
        self.assertEqual(pilot_rep["world_both_correct_count"], 48)
        self.assertEqual(pilot_rep["macro_task_success"], 1.0)

    def test_cross_swapped_references_score_zero_percent(self) -> None:
        for name, rows in [("dev", self.dev_rows), ("pilot", self.pilot_rows)]:
            by_world: dict[str, dict[str, dict]] = {}
            for r in rows:
                by_world.setdefault(r["world_id"], {})[r["variant"]] = r
            swapped_preds: dict[str, tuple[str, str | None]] = {}
            for pair in by_world.values():
                swapped_preds[pair["orig"]["case_id"]] = (pair["cf"]["reference_output"], "stop")
                swapped_preds[pair["cf"]["case_id"]] = (pair["orig"]["reference_output"], "stop")
            rep = score_mt_probe.score_dataset(rows, swapped_preds)
            failures = [r for r in rep["per_case"] if r["passed"]]
            self.assertEqual(
                rep["pass_count"],
                0,
                f"{name} cross-swap passed unexpectedly: {[f['case_id'] for f in failures]}",
            )


class TestMtProbeScorerEdgeCases(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.dev_rows = score_mt_probe.load_jsonl(SUITE_DIR / "mt_dev.jsonl")
        cls.jt_item = next(r for r in cls.dev_rows if r["domain"] == "json_transform")
        cls.gp_item = next(r for r in cls.dev_rows if r["domain"] == "graph_path")
        cls.cp_item = next(r for r in cls.dev_rows if r["domain"] == "code_patch")

    def test_unclosed_think_truncation(self) -> None:
        res = score_mt_probe.score_single(
            self.jt_item,
            "<think>Let me scan the records carefully...",
            finish_reason="length",
        )
        self.assertEqual(res["outcome"], "TRUNCATED_IN_THINK")
        self.assertFalse(res["passed"])

    def test_closed_think_with_valid_answer(self) -> None:
        resp = f"<think>Verified step by step.</think>\n```json\n{self.jt_item['reference_output']}\n```"
        res = score_mt_probe.score_single(self.jt_item, resp, finish_reason="stop")
        self.assertEqual(res["outcome"], "PASS")
        self.assertTrue(res["passed"])

    def test_truncated_output_outside_think(self) -> None:
        res = score_mt_probe.score_single(
            self.jt_item,
            '{"ids": ["ax11"], "count":',
            finish_reason="length",
        )
        self.assertEqual(res["outcome"], "TRUNCATED_OUTPUT")

    def test_markdown_fence_extraction_for_code_patch(self) -> None:
        fenced = f"Here is the fix:\n```python\n{self.cp_item['reference_output']}\n```\nDone."
        res = score_mt_probe.score_single(self.cp_item, fenced, finish_reason="stop")
        self.assertEqual(res["outcome"], "PASS")

    def test_completion_style_closing_fence_for_code_patch(self) -> None:
        resp = f"{self.cp_item['reference_output']}\n```"
        res = score_mt_probe.score_single(self.cp_item, resp, finish_reason="stop")
        self.assertEqual(res["outcome"], "PASS")

    def test_timeout_infinite_loop(self) -> None:
        fn_name = self.cp_item["oracle_spec"]["fn_name"]
        bad_code = f"def {fn_name}(text):\n    while True:\n        pass\n"
        t0 = time.monotonic()
        res = score_mt_probe.score_single(self.cp_item, bad_code, finish_reason="stop")
        elapsed = time.monotonic() - t0
        self.assertEqual(res["outcome"], "TIMEOUT")
        self.assertLessEqual(elapsed, 2.5)

    def test_unsafe_code_blocked_by_ast(self) -> None:
        fn_name = self.cp_item["oracle_spec"]["fn_name"]
        for snippet in [
            f"import os\ndef {fn_name}(text):\n    return ''\n",
            f"def {fn_name}(text):\n    return eval('1+1')\n",
            f"def {fn_name}(text):\n    open('/etc/hosts')\n    return ''\n",
            f"def {fn_name}(text):\n    return ().__class__.__mro__\n",
        ]:
            res = score_mt_probe.score_single(self.cp_item, snippet, finish_reason="stop")
            self.assertEqual(res["outcome"], "UNSAFE_CODE", snippet)

    def test_hallucinated_graph_edge_and_prefix_valid_hops(self) -> None:
        sp = self.gp_item["oracle_spec"]
        ep = sp["expected_path"]
        # Keep first 2 valid hops (3 nodes), then hallucinate a bogus jump to sink
        bad_path = [ep[0], ep[1], ep[2], "BOGUS99", ep[-1]]
        resp = json.dumps({
            "path": bad_path,
            "hops": len(bad_path) - 1,
            "terminal_tag": sp["expected_terminal_tag"],
        })
        res = score_mt_probe.score_single(self.gp_item, resp, finish_reason="stop")
        self.assertEqual(res["outcome"], "INVALID_TRAJECTORY")
        self.assertEqual(res["prefix_valid_hops"], 2)
        self.assertTrue(res["fields"]["start_exact"])
        self.assertTrue(res["fields"]["first_hop_exact"])
        self.assertFalse(res["fields"]["path_exact"])

    def test_partial_jt_fields_early_vs_late(self) -> None:
        exp = self.jt_item["oracle_spec"]["expected"]
        wrong_late = dict(exp)
        wrong_late["max_id"] = "wrong99"
        res = score_mt_probe.score_single(self.jt_item, json.dumps(wrong_late), finish_reason="stop")
        self.assertEqual(res["outcome"], "WRONG_VALUE")
        self.assertTrue(res["fields"]["ids_0_exact"])
        self.assertTrue(res["fields"]["ids_exact"])
        self.assertTrue(res["fields"]["count_exact"])
        self.assertTrue(res["fields"]["sum_exact"])
        self.assertFalse(res["fields"]["max_id_exact"])

    def test_exact_mcnemar_math(self) -> None:
        self.assertAlmostEqual(score_mt_probe.exact_mcnemar_p(0, 0), 1.0, places=12)
        self.assertAlmostEqual(score_mt_probe.exact_mcnemar_p(6, 0), 2.0 / 64.0, places=12)
        self.assertAlmostEqual(score_mt_probe.exact_mcnemar_p(1, 5), 2.0 * (1 + 6) / 64.0, places=12)
        self.assertAlmostEqual(score_mt_probe.exact_mcnemar_p(3, 3), 1.0, places=12)

    def test_paired_bootstrap_and_gates_and_cli(self) -> None:
        rows = self.dev_rows
        worlds = sorted({r["world_id"] for r in rows})
        # Make candidate pass 100% of worlds; baseline fails first 12 worlds (4 per domain)
        fail_worlds = set(worlds[:4] + worlds[8:12] + worlds[16:20])
        cand_map = {r["case_id"]: (r["reference_output"], "stop") for r in rows}
        base_map = {
            r["case_id"]: (
                r["reference_output"] if r["world_id"] not in fail_worlds else "garbage",
                "stop",
            )
            for r in rows
        }
        cand_rep = score_mt_probe.score_dataset(rows, cand_map)
        base_rep = score_mt_probe.score_dataset(rows, base_map)
        comp = score_mt_probe.compare_runs(cand_rep, base_rep, n_resamples=2000, seed=4090)

        c = comp["world_both_correct_contingency"]
        self.assertEqual(c["repaired"], 12)
        self.assertEqual(c["broken"], 0)
        self.assertEqual(c["both_pass"], 12)
        self.assertEqual(c["both_fail"], 0)
        self.assertAlmostEqual(c["exact_mcnemar_p_two_sided"], 2.0 / (2 ** 12), places=12)
        self.assertAlmostEqual(comp["bootstrap"]["macro_task_success"]["delta"], 0.5, places=12)
        self.assertTrue(comp["gates"]["macro_task_success"]["H1_superiority"])
        self.assertTrue(comp["gates"]["macro_task_success"]["H3_r3_non_inferiority"])

        # CLI end-to-end smoke check
        with tempfile.TemporaryDirectory() as tmp:
            tpath = Path(tmp)
            cand_file = tpath / "cand.jsonl"
            base_file = tpath / "base.jsonl"
            out_file = tpath / "report.json"
            cand_file.write_text(
                "\n".join(json.dumps({"case_id": k, "response": v[0], "finish_reason": v[1]}) for k, v in cand_map.items()) + "\n",
                encoding="utf-8",
            )
            base_file.write_text(
                "\n".join(json.dumps({"case_id": k, "response": v[0], "finish_reason": v[1]}) for k, v in base_map.items()) + "\n",
                encoding="utf-8",
            )
            proc = subprocess.run(
                [
                    sys.executable,
                    str(SUITE_DIR / "score_mt_probe.py"),
                    "--dataset",
                    str(SUITE_DIR / "mt_dev.jsonl"),
                    "--predictions",
                    str(cand_file),
                    "--baseline",
                    str(base_file),
                    "--bootstrap-resamples",
                    "500",
                    "--out",
                    str(out_file),
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertIn("Paired vs baseline:", proc.stdout)
            report = json.loads(out_file.read_text(encoding="utf-8"))
            self.assertEqual(report["candidate"]["pass_count"], 48)
            self.assertEqual(report["baseline"]["pass_count"], 24)


if __name__ == "__main__":
    unittest.main()

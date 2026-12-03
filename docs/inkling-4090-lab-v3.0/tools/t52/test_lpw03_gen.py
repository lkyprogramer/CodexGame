#!/usr/bin/env python3
"""CPU tests for lpw03_gen.py: channel spans, failure classes, identity, completeness and pairing.
usage: python3 -IB test_lpw03_gen.py"""
import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("lpw03_gen", HERE / "lpw03_gen.py")
G = importlib.util.module_from_spec(spec)
spec.loader.exec_module(G)
EOT, MSG_END, STOP = 200010, 200010, 200006


def prob(i, fam="math", split="train", ans=7):
    return {"id": i, "family": fam, "split": split, "sig": "g-" + i, "prompt": "p", "answer": {"int": ans}}


def rec(p, r_t, truncated=False, score=1, cls="pass", n_out=10, prompt_ok=True, build="b"):
    return {"problem_id": p["id"], "group_id": p["sig"], "split": p["split"], "family": p["family"], "build_sha256": build, "branch": "E",
            "R_T": r_t, "base_identity": {"model": ["m"]}, "backend_identity": {"astral_sha256": "a"}, "tokenizer_sha256": "t",
            "template_sha256": "c", "prompt_token_ids": [1] * 20, "prompt_ids_equal_engine": prompt_ok, "channel_spans": {},
            "output_token_ids": [5] * n_out, "content": "", "finish": "length" if truncated else "stop", "truncated": truncated,
            "prefill_s": 0.1, "generation_s": 1.0, "wall_s": 1.1, "peak_mib": 1, "scorer_version": "v", "score": score, "failure_class": cls}


class Spans(unittest.TestCase):
    def test_engine_layout(self):
        # the T0 engine layout: model, thinking ... end, model, final ... end, stop (math-train-0000 R1)
        out = [G.MSG_MODEL, G.CH_THINK, 11, 12, 13, MSG_END, G.MSG_MODEL, G.CH_FINAL, 21, 22, MSG_END, STOP]
        self.assertEqual(G.spans(out), {"thinking": [[2, 5]], "final": [[8, 10]]})

    def test_stop_without_end(self):
        out = [G.MSG_MODEL, G.CH_FINAL, 21, 22, STOP]
        self.assertEqual(G.spans(out), {"final": [[2, 4]]})

    def test_truncated_in_thinking(self):
        self.assertEqual(G.spans([G.MSG_MODEL, G.CH_THINK, 11, 12]), {"thinking": [[2, 4]]})

    def test_truncated_in_final_and_two_thinking_messages(self):
        out = [G.MSG_MODEL, G.CH_THINK, 11, MSG_END, G.MSG_MODEL, G.CH_THINK, 12, MSG_END, G.MSG_MODEL, G.CH_FINAL, 21, 22]
        self.assertEqual(G.spans(out), {"thinking": [[2, 3], [6, 7]], "final": [[10, 12]]})


class Classes(unittest.TestCase):
    def test_math(self):
        p = prob("m")
        self.assertEqual(G.failure_class(p, "ANSWER: 7", False, 1), "pass")
        self.assertEqual(G.failure_class(p, "ANSWER: 8", False, 0), "wrong")
        self.assertEqual(G.failure_class(p, "no answer line", False, 0), "no_answer")
        self.assertEqual(G.failure_class(p, "ANSWER: 8", True, 0), "truncated")

    def test_struct_and_retr(self):
        self.assertEqual(G.failure_class(prob("s", "struct"), '{"a": 1}', False, 0), "wrong")
        self.assertEqual(G.failure_class(prob("s", "struct"), "none", False, 0), "no_answer")
        self.assertEqual(G.failure_class(prob("r", "retr"), "ANSWER: x | 1,2", False, 0), "wrong")
        self.assertEqual(G.failure_class(prob("r", "retr"), "x", False, 0), "no_answer")

    def test_code(self):
        p = {"id": "c", "family": "code", "answer": {"lang": "python"}}
        self.assertEqual(G.failure_class(p, "def solve(a):\n    return 0\n", False, 0), "wrong")
        self.assertEqual(G.failure_class(p, "no code", False, 0), "no_answer")


class Controls(unittest.TestCase):
    def test_tools_dir_on_path(self):
        import sys
        self.assertIn(str(HERE), sys.path)

    def test_controls_report_failures(self):
        class FakeD2:
            JAVA_HELPER = ""
            ok = True

            def score(self, p, text):
                if p["family"] == "code":
                    return int(self.ok and "987654" not in text)
                return int(self.ok)

            def gold_text(self, p):
                return "ref"

            def java_src(self, ops, agg):
                return "class Solution {}"

            def run_java(self, src, tests):
                return self.ok

        code = lambda i, lang: {"id": i, "family": "code", "split": "train", "answer": {"lang": lang, "ops": [["x", [1]]], "agg": "sum", "tests": []}}
        probs = [prob("m"), prob("s", "struct"), prob("r", "retr"), code("c1", "python"), code("c2", "python"), code("c3", "java")]
        d = FakeD2()
        self.assertEqual(G.controls(d, probs), [])
        d.ok = False
        self.assertEqual(len(G.controls(d, probs)), 6)


class ScoreSplits(unittest.TestCase):
    def test_controls_use_the_whole_train_split(self):
        # v3.0.112 regression: lpw03_eval.sh scores dev / screen runs (LPW03_SPLITS=dev, LPW03_LIMIT=4); the scorer
        # controls must still find their train problems (the first evaluation stopped with StopIteration).
        class D2:
            JAVA_HELPER = ""

            def score(self, p, text):
                return int(p["family"] != "code" or "987654" not in text)

            def gold_text(self, p):
                return "ref"

        code = lambda i: {"id": i, "family": "code", "split": "train", "answer": {"lang": "python"}}
        data = [prob("m"), prob("s", "struct"), prob("r", "retr"), code("c1"), code("c2"), prob("md", "math", "dev")]

        def problems(splits=None, limit=None):
            splits = G.SPLITS if splits is None else splits
            return [p for p in data if p["split"] in splits], "b"

        saved = (G.mod, G.problems, G.SPLITS, G.LIMIT)
        G.mod, G.problems, G.SPLITS, G.LIMIT = (lambda name: D2()), problems, ("dev",), 4
        try:
            with tempfile.TemporaryDirectory() as d:
                self.assertEqual(G.score(d), 0)
        finally:
            G.mod, G.problems, G.SPLITS, G.LIMIT = saved


class Identity(unittest.TestCase):
    def test_lock_entries_and_size_check(self):
        with tempfile.TemporaryDirectory() as d:
            m = Path(d) / "models" / "varloop-native"
            m.mkdir(parents=True)
            (m / "model-00001-of-00001.safetensors").write_bytes(b"x" * 10)
            (m / "tokenizer.json").write_text("{}")
            (m / "chat_template.jinja").write_text("t")
            ast = Path(d) / "astral"
            ast.write_bytes(b"bin")
            other = Path(d) / "models" / "other" / "model.safetensors"
            lock = {"files": [{"path": str(m / "model-00001-of-00001.safetensors"), "size": 10, "sha256": "s1", "model": "org/varloop", "hf_revision": "r1"},
                              {"path": str(other), "size": 3, "sha256": "s2", "model": "org/other", "hf_revision": "r2"}]}
            (Path(d) / "models" / "models.lock.json").write_text(json.dumps(lock))
            out = Path(d) / "run"
            self.assertEqual(G.identity(str(ast), "abc1234", str(m), str(out)), 0)
            ident = json.loads((out / "identity.json").read_text())
            self.assertEqual(ident["base"]["shards_sha256"], {"model-00001-of-00001.safetensors": "s1"})
            self.assertEqual((ident["base"]["model"], ident["base"]["hf_revision"]), (["org/varloop"], ["r1"]))
            self.assertEqual(ident["backend"], {"astral_sha256": hashlib.sha256(b"bin").hexdigest(), "fork_commit": "abc1234"})
            (m / "model-00001-of-00001.safetensors").write_bytes(b"x" * 11)
            with self.assertRaises(SystemExit):
                G.identity(str(ast), "abc1234", str(m), str(out))


class Check(unittest.TestCase):
    def run_check(self, probs, recs_by_depth):
        with tempfile.TemporaryDirectory() as d:
            for r_t, recs in recs_by_depth.items():
                (Path(d) / f"scored_r{r_t}.jsonl").write_text("".join(json.dumps(x) + "\n" for x in recs))
            saved, G.problems = G.problems, lambda: (probs, "b")
            try:
                rc = G.check(d)
            finally:
                G.problems = saved
            pairing = json.loads((Path(d) / "pairing.json").read_text())
        return rc, pairing

    def test_complete_and_pairing(self):
        probs = [prob("a"), prob("b"), prob("c", split="dev")]
        r1 = [rec(p, 1) for p in probs]
        r3 = [rec(probs[0], 3), rec(probs[1], 3, truncated=True, score=0, cls="truncated"), rec(probs[2], 3)]
        rc, pairing = self.run_check(probs, {1: r1, 3: r3})
        self.assertEqual((rc, pairing), (0, {"train_ids": ["a"], "dev_ids": ["c"]}))

    def test_rejects_missing_duplicate_and_bad_records(self):
        probs = [prob("a"), prob("b")]
        good = {1: [rec(p, 1) for p in probs], 3: [rec(p, 3) for p in probs]}
        bads = ({1: good[1][:1], 3: good[3]},
                {1: good[1] + good[1][:1], 3: good[3]},
                {1: [rec(probs[0], 1, prompt_ok=False), good[1][1]], 3: good[3]},
                {1: [rec(probs[0], 1, n_out=1005), good[1][1]], 3: good[3]},
                {1: [rec(probs[0], 1, build="x"), good[1][1]], 3: good[3]},
                {1: [rec(probs[0], 1, cls="other"), good[1][1]], 3: good[3]},
                {1: good[1], 3: [dict(good[3][0], backend_identity={"astral_sha256": "z"}), good[3][1]]})
        for bad in bads:
            self.assertEqual(self.run_check(probs, bad)[0], 1)
        self.assertEqual(self.run_check(probs, good)[0], 0)

    def test_cap_boundary(self):
        probs = [prob("a")]
        ok = {1: [rec(probs[0], 1, n_out=1004)], 3: [rec(probs[0], 3, n_out=1004)]}
        self.assertEqual(self.run_check(probs, ok)[0], 0)


if __name__ == "__main__":
    unittest.main(verbosity=1)

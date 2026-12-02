#!/usr/bin/env python3
"""CPU tests for t55fb_sum.py on synthetic run directories. usage: python3 -IB test_t55fb.py"""
import contextlib
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("t55fb_sum", HERE / "t55fb_sum.py")
F = importlib.util.module_from_spec(spec)
spec.loader.exec_module(F)
C = json.loads((HERE / "t55fb_contract.json").read_text())
N = C["generate_tokens"]
NAMES = [s[0] for s in C["session"]["sequence"]]


def write(o, name, arm, rounds, toks=None, plain=N, rc="0"):
    g = Path(o) / "gen"
    g.mkdir(parents=True, exist_ok=True)
    toks = toks if toks is not None else list(range(N))
    (g / f"{name}_{arm}.rc").write_text(rc + "\n")
    (g / f"{name}_{arm}.txt").write_text(
        f"run 0: prefill 38 tok 9.1 ms; decode {N - 1} tok in 1.9 s = 270.0 tok/s; {len(rounds)} rounds, 3.4 tokens/round, acceptance 40.0% of 900 verified drafts\n"
        f"plain decode {N} tok at 160.0 tok/s; spec output equals plain greedy for the first {plain} / {N} tokens\n"
        "spec tokens: " + json.dumps(toks) + "\n")
    (g / f"{name}_{arm}.rounds.jsonl").write_text("".join(json.dumps({"pos": p, "k": k, "acc": a, "ms": 9.0}) + "\n" for p, k, a in rounds))


def write_session(o, arm, texts, rounds, tokens=256):
    rs = [{"name": x, "input": "i", "setting": None, "text": texts[x], "finish_reason": "length", "completion_tokens": tokens, "seconds": 1.0} for x in NAMES]
    (Path(o) / f"session_{arm}.json").write_text(json.dumps(rs))
    (Path(o) / f"session_{arm}.rounds.jsonl").write_text("".join(json.dumps({"pos": p, "k": k, "acc": a}) + "\n" for p, k, a in rounds))


def make(o, engaged=True, same=True, sha=None, sess_texts=None, sess_engaged=True, sess_missing=False, **kw):
    Path(o).mkdir(exist_ok=True)
    (Path(o) / "executable.sha256").write_text((sha or C["executable"]["sha256"]) + "  astral\n")
    base = [(38 + 4 * i, 3, 2) for i in range(120)]
    alt = base[:5] + [(58, 1, 1)] + base[6:]
    for k in C["cases"]:
        write(o, k["name"], "burst", base)
        if k["expect"] == "engaged":
            write(o, k["name"], "default", alt if engaged else base, **kw)
        else:
            write(o, k["name"], "default", base if same else alt, **kw)
    texts = {"A": "a", "B": "b", "C": "c", "D": "b", "E": "a", "F": "f", "G": "b"}
    write_session(o, "burst", texts, base)
    if not sess_missing:
        write_session(o, "default", sess_texts or texts, alt if sess_engaged else base)


class T(unittest.TestCase):
    def run_sum(self, **kw):
        with tempfile.TemporaryDirectory() as d:
            make(d, **kw)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = F.summary(C, d)
            return rc, buf.getvalue().strip().splitlines()[-1]

    def test_plan(self):
        p = F.plan(C)
        self.assertEqual(len(p), 2 * len(C["cases"]))
        self.assertEqual(p[0], "g32k_g burst g32k - 0 ASTRAL_SPEC_POLICY=burst")
        self.assertEqual(p[1], "g32k_g default g32k - 0")
        self.assertEqual(p[2], "g128k_g default g128k - 1")
        self.assertIn("g32k_s1 burst g32k 1,1,20261203 0 ASTRAL_SPEC_POLICY=burst", p)

    def test_inputs(self):
        with tempfile.TemporaryDirectory() as d:
            corpus, t54 = Path(d) / "ids.json", Path(d) / "t54"
            corpus.write_text(json.dumps(list(range(310761))))
            t54.mkdir()
            (t54 / "p00.ids").write_text("1 2 3")
            with contextlib.redirect_stdout(io.StringIO()):
                F.inputs(C, Path(d) / "run", corpus, t54)
            g = (Path(d) / "run" / "inputs" / "g32k.ids").read_text().split()
            g1 = (Path(d) / "run" / "inputs" / "g32767.ids").read_text().split()
            self.assertEqual((len(g), g[0], len(g1)), (32768, "60000", 32767))
            self.assertEqual(g1, g[:-1])
            self.assertEqual(len((Path(d) / "run" / "inputs" / "g128k.ids").read_text().split()), 130944)
            self.assertEqual((Path(d) / "run" / "inputs" / "p00.ids").read_text(), "1 2 3")
            self.assertEqual(len((Path(d) / "run" / "inputs" / "short.ids").read_text().split()), 1000)

    def test_pass(self):
        self.assertEqual(self.run_sum(), (0, "T55-FB verdict: PASS"))

    def test_fail(self):
        self.assertEqual(self.run_sum(engaged=False)[1], "T55-FB verdict: FAIL")
        self.assertEqual(self.run_sum(same=False)[1], "T55-FB verdict: FAIL")
        self.assertEqual(self.run_sum(toks=[1] * N)[1], "T55-FB verdict: FAIL")
        self.assertEqual(self.run_sum(plain=500)[1], "T55-FB verdict: FAIL")
        self.assertEqual(self.run_sum(sha="0" * 64)[1], "T55-FB verdict: FAIL")
        self.assertEqual(self.run_sum(sess_engaged=False)[1], "T55-FB verdict: FAIL")
        t = {"A": "a", "B": "b", "C": "c", "D": "b", "E": "a", "F": "f", "G": "x"}
        self.assertEqual(self.run_sum(sess_texts=t)[1], "T55-FB verdict: FAIL")
        t = {"A": "a", "B": "b", "C": "z", "D": "b", "E": "a", "F": "f", "G": "b"}
        self.assertEqual(self.run_sum(sess_texts=t)[1], "T55-FB verdict: FAIL")

    def test_invalid(self):
        self.assertEqual(self.run_sum(rc="1"), (1, "T55-FB verdict: INVALID"))
        self.assertEqual(self.run_sum(sess_missing=True), (1, "T55-FB verdict: INVALID"))


if __name__ == "__main__":
    unittest.main(verbosity=1)

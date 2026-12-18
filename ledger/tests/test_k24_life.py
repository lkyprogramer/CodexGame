import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

K24 = Path(__file__).resolve().parents[1] / "tools" / "k24"
spec = importlib.util.spec_from_file_location("k24_life", K24 / "k24_life.py")
life = importlib.util.module_from_spec(spec)
spec.loader.exec_module(life)


def req(name, n=8192, text="t", cancel=False, events=None):
    r = {"name": name, "n": n, "offset": 0, "speculative": True}
    if cancel:
        r.update(cancel_sent_after_s=0.5, events=events or [])
    else:
        r.update(text=text + name, finish_reason="length", usage={"prompt_tokens": n, "completion_tokens": 64})
    return r


def requests(**kw):
    out = [req(x) for x in "ABCD"]
    out.append(req("E", 30000, cancel=True, events=kw.get("events", [["spec", "target", 0, 2048], ["spec", "draft", 0, 2048],
                                                                    ["spec", "target", 2048, 2048], ["spec", "cancel", 4096, 2048]])))
    out += [req(x) for x in "FGHJK"]
    i = req("I")
    i["text"] = kw.get("i_text", "tA")
    out.append(i)
    return out


class K24Life(unittest.TestCase):
    def judge(self, off, on, rows_off, rows_on, log_on="x\nK24 prefill graph reused\n", log_off="x\n"):
        with tempfile.TemporaryDirectory() as d:
            o = Path(d)
            for a, v, rows, log in (("off", off, rows_off, log_off), ("on", on, rows_on, log_on)):
                (o / f"life_{a}.json").write_text(json.dumps(v))
                (o / f"spec_{a}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
                (o / f"serve_{a}.log").write_text(log)
            return subprocess.run([sys.executable, "-I", "-B", str(K24 / "k24_life_judge.py"), d], capture_output=True, text=True)

    rows = [{"pos": 8192, "k": 6, "acc": 3, "ms": 1.0, "proposed": [1, 2]}]

    def test_pass(self):
        r = self.judge(requests(), requests(), self.rows, [dict(self.rows[0], ms=2.0)])
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("K24_LIFE PASS", r.stdout)

    def test_proposals_differ(self):
        r = self.judge(requests(), requests(), self.rows, [dict(self.rows[0], proposed=[1, 3])])
        self.assertEqual(r.returncode, 1)
        self.assertIn("rounds", r.stdout)

    def test_no_rows(self):
        self.assertEqual(self.judge(requests(), requests(), [], []).returncode, 1)

    def test_text_differs(self):
        on = requests()
        on[1]["text"] = "other"
        self.assertEqual(self.judge(requests(), on, self.rows, self.rows).returncode, 1)

    def test_repeat_must_match(self):
        self.assertEqual(self.judge(requests(i_text="tX"), requests(i_text="tX"), self.rows, self.rows).returncode, 1)

    def test_cancel_required(self):
        ev = [["spec", "target", 0, 2048], ["spec", "draft", 0, 2048]]
        self.assertEqual(self.judge(requests(events=ev), requests(), self.rows, self.rows).returncode, 1)

    def test_prefill_after_cancel(self):
        ev = [["spec", "cancel", 4096, 2048], ["spec", "target", 6144, 2048]]
        self.assertEqual(self.judge(requests(), requests(events=ev), self.rows, self.rows).returncode, 1)

    def test_marker(self):
        self.assertEqual(self.judge(requests(), requests(), self.rows, self.rows, log_on="x\n").returncode, 1)
        self.assertEqual(self.judge(requests(), requests(), self.rows, self.rows, log_off="K24 prefill graph reused\n").returncode, 1)

    def test_short_output(self):
        on = requests()
        on[0]["usage"]["completion_tokens"] = 10
        self.assertEqual(self.judge(requests(), on, self.rows, self.rows).returncode, 1)

    def test_event_parser(self):
        with tempfile.NamedTemporaryFile("w", suffix=".log", delete=False) as f:
            f.write("noise\nprefill_block mode=spec phase=target pos=0 rows=2048 total=30000\n"
                    "prefill_block mode=spec phase=target pos=0 rows=2048 total=10000\n"
                    "prefill_block mode=plain phase=cancel pos=2048 rows=2048 total=30000\n")
        p = Path(f.name)
        try:
            self.assertEqual(life.events(p, 0, p.stat().st_size, 30000),
                             [["spec", "target", 0, 2048], ["plain", "cancel", 2048, 2048]])
            self.assertEqual(life.events(p, 6, p.stat().st_size, 10000), [["spec", "target", 0, 2048]])
        finally:
            p.unlink()

    def test_sequence(self):
        names = [s[0] for s in life.SEQUENCE]
        self.assertEqual(sorted(names), sorted("ABCDEFGHIJK"))
        by = {s[0]: s for s in life.SEQUENCE}
        self.assertEqual(by["E"][1:3], by["G"][1:3])
        self.assertEqual(by["I"][1:3], by["A"][1:3])
        self.assertEqual([s[0] for s in life.SEQUENCE if s[4]], ["E"])
        self.assertEqual([s[0] for s in life.SEQUENCE if s[1] == 30000], ["E", "G"])


if __name__ == "__main__":
    unittest.main()

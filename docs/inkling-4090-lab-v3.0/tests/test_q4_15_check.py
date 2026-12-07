"""q4_15_check (tools/q4/q4_15_check.py): legal receipts pass; each broken fact fails: a build step or an api clippy
diagnostic, the G1 oracle, a token off the CLI (speculative, plain, or plain without a draft), a wrong mode, a cancel
that did not stop the prefill or came late, a next request off a fresh session, an admission answer, a stop token sent
or positions committed past the output beyond one round, a stop string missed in the content, a decode more than 1%
(engine) or 2% (client) slower than the CLI, a tool-protocol error or no complete round trip (Q4-15)."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "q4"))
import q4_15_check as ck  # noqa: E402

N = 192


def toks(p, salt=0):
    return [(31 * j + 97 * ck.PROMPTS.index(p) + salt) % 1000 for j in range(N)]


class Check(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.q, self.cli = Path(self.d.name, "q"), Path(self.d.name, "cli")
        self.q.mkdir()
        self.cli.mkdir()
        for p in ck.PROMPTS:
            for k in range(1, ck.ROUNDS + 1):
                j = {"plain": {"tokens": toks(p), "decode_ms": 9.0 * (N - 1), "steps": N - 1},
                     "spec": {"tokens": toks(p, 1), "produced": N + 4, "decode_ms": 4.0 * (N + 3)}}
                (self.cli / ("S_%s_on_r%d.json" % (p, k))).write_text(json.dumps(j))
        (self.q / "build.txt").write_text("build=0\nclippy=0\nfmt=0\ntest_api=0\ntest_model=0\n")
        (self.q / "g1.json").write_text(json.dumps({"n": 13, "layout_ok": 13, "controls_ok": 13, "flat_equal": 9, "pass": True}))
        rc = lambda t, mode: {"mode": mode, "finish": "length", "tokens": t}
        self.A = {"g3": {}, "g6_spec": {}, "g5": {
            "too_long": {"status": 400, "receipts_added": 0}, "max_tokens_too_big": {"status": 400, "receipts_added": 0},
            "tool_choice_required": {"status": 400}, "image_part": {"status": 400}, "effort_medium": {"status": 400},
            "thinking_conflict": {"status": 400}, "health": 200, "ready": 200,
            "eos": {"status": 200, "finish": "stop", "block": 8, "receipt": {"finish": "stop", "tokens": [5, 6], "committed_end": 120, "prompt_tokens": 110, "worker_enqueued_tokens": 2}},
            "stop_content_only": {"status": 200, "finish": "stop", "content": "Th", "reasoning": "The sea"}},
            "g7": [{"scenario": 0, "turns": [{"status": 200, "finish": "tool_calls", "args_json": True}, {"status": 200, "finish": "stop", "args_json": True}]},
                   {"scenario": 1, "turns": [{"status": 200, "finish": "stop", "args_json": True}]},
                   {"scenario": 2, "turns": [{"status": 200, "finish": "tool_calls", "args_json": True}, {"status": 200, "finish": "stop", "args_json": True}]}]}
        self.B = {"g3": {}, "g6_plain": {}, "g4": {"prompt_tokens": 20000, "close_s": 3.0, "ready": 200,
                                                   "receipt": {"finish": "cancelled", "committed_end": 3200, "elapsed_us": 3_400_000}, "after": {"status": 200, "tokens": toks("a1")}}}
        for p in ck.PROMPTS:
            self.A["g3"][p + "_spec"] = {"status": 200, "receipt": rc(toks(p, 1), "spec")}
            self.A["g3"][p + "_plain"] = {"status": 200, "receipt": rc(toks(p), "plain")}
            self.B["g3"][p + "_plain"] = {"status": 200, "receipt": rc(toks(p), "plain")}
            # 192 sent, 196 produced by 30 rounds: the per-token time counts the produced ones, as the CLI does.
            self.A["g6_spec"][p] = [{"status": 200, "mode": "spec", "emitted": N, "rounds": 30, "accepted": 165, "decode_ms": 4.0 * 195,
                                     "first_text_s": 1.0, "last_text_s": 1.0 + 4.05 * 195 / 1e3} for _ in range(3)]
            self.B["g6_plain"][p] = [{"status": 200, "mode": "plain", "emitted": N, "decode_ms": 9.05 * (N - 1),
                                      "first_text_s": 1.0, "last_text_s": 1.0 + 9.1 * (N - 1) / 1e3} for _ in range(3)]

    def tearDown(self):
        self.d.cleanup()

    def verdict(self):
        (self.q / "A.json").write_text(json.dumps(self.A))
        (self.q / "B.json").write_text(json.dumps(self.B))
        return ck.check(self.q, self.cli)

    def fails(self, needle):
        r = self.verdict()
        self.assertEqual(r["verdict"], "FAIL")
        self.assertTrue(any(needle in f for f in r["fails"]), r["fails"])

    def test_pass(self):
        r = self.verdict()
        self.assertEqual(r["fails"], [])
        self.assertEqual(r["verdict"], "PASS")
        self.assertAlmostEqual(r["g6"]["a1_spec"]["engine_ratio"], 1.0)

    def test_build_step(self):
        (self.q / "build.txt").write_text("build=0\nclippy=2\nfmt=0\ntest_api=0\ntest_model=0\n")
        self.fails("G0 clippy")

    def test_g1(self):
        (self.q / "g1.json").write_text(json.dumps({"n": 13, "layout_ok": 12, "controls_ok": 13, "pass": False}))
        self.fails("G1")

    def test_spec_token(self):
        self.A["g3"]["a2_spec"]["receipt"]["tokens"][100] += 1
        self.fails("G3 a2 spec")

    def test_plain_without_draft(self):
        self.B["g3"]["l_plain"]["receipt"]["tokens"] = toks("l", 2)
        self.fails("G3 l plain_nodraft")

    def test_mode(self):
        self.A["g3"]["a1_plain"]["receipt"]["mode"] = "spec"
        self.fails("G3 a1 plain")

    def test_cancel_not_stopped(self):
        self.B["g4"]["receipt"]["committed_end"] = 20000
        self.fails("G4 committed_end")

    def test_cancel_late(self):
        self.B["g4"]["receipt"]["elapsed_us"] = 4_100_000
        self.fails("G4 latency")

    def test_next_request(self):
        self.B["g4"]["after"]["tokens"] = toks("a2")
        self.fails("G4 next request")

    def test_admission(self):
        self.A["g5"]["too_long"]["receipts_added"] = 1
        self.fails("G5 too_long")
        self.A["g5"]["too_long"]["receipts_added"] = 0
        self.A["g5"]["effort_medium"]["status"] = 200
        self.fails("G5 effort_medium")

    def test_stop_token_sent(self):
        self.A["g5"]["eos"]["receipt"]["tokens"] = [5, 248046]
        self.fails("G5 eos: a stop token")

    def test_tail_work(self):
        self.A["g5"]["eos"]["receipt"]["committed_end"] = 121
        self.fails("past the output")

    def test_stop_string(self):
        self.A["g5"]["stop_content_only"]["content"] = "The"
        self.fails("G5 stop string")

    def test_engine_slow(self):
        for x in self.A["g6_spec"]["a3"]:
            x["decode_ms"] = 4.05 * 195
        self.fails("G6 a3 spec")

    def test_client_slow(self):
        for x in self.B["g6_plain"]["a1"]:
            x["last_text_s"] = 1.0 + 9.2 * (N - 1) / 1e3
        self.fails("G6 a1 plain")

    def test_tool_error(self):
        self.A["g7"][1]["turns"][0]["args_json"] = False
        self.fails("G7 protocol errors")

    def test_no_round_trip(self):
        for c in self.A["g7"]:
            c["turns"] = [{"status": 200, "finish": "stop", "args_json": True}]
        self.fails("G7 no complete")


if __name__ == "__main__":
    unittest.main()

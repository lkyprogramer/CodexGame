"""lq_pw05_check (tools/q4/lq_pw05_check.py): legal receipts pass; each broken fact fails: a state-only transaction row
off the reference, a fault arm not caught, a wrong commit mode, a ledger without the record, the replay's rows not the
state-only's, a regression sha256, spec tokens or rounds off Q4-13's, a missing run line; a gain below 3% on one prompt
gives NO_BENEFIT (v3.0.217)."""
import json, os, random, shutil, sys, tempfile, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "q4"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_q4_12_check as t12  # noqa: E402  (sets q4_12_check's small VOCAB, PROMPTS, SPARSE_FROM)
import q4_12_check as q12  # noqa: E402
import lq_pw05_check as ck  # noqa: E402
import lq_pw04_check as pw4  # noqa: E402

LEDGER = 1000


def txn_dir(d, mode, plan, rng):
    os.makedirs(d)
    arms = (ck.X_ARMS if plan == "b" else ck.LOOP_ARMS) if mode == "X" else {"txn": "None"}
    saved = (q12.ARMS, q12.TAIL)
    q12.ARMS, q12.TAIL = arms, ck.TAIL
    try:
        for p, n in q12.PROMPTS.items():
            t12.make_prompt(d, p, n, random.Random(11 if p == "s" else 12))
            j = json.loads(Path(d, p + ".json").read_text())
            j.update({"commit_mode": "StateOnly" if mode == "X" else "Replay", "visits": ck.PLANS[plan],
                      "loop": None if plan == "b" else {"passes": int(plan[1])},
                      "memory": {"ledger_match": True, "ledger": [{"name": "txn_record", "planned": LEDGER, "allocated": LEDGER}] if mode == "X" else []}})
            if mode == "X":
                j["record_bytes"] = LEDGER
            Path(d, p + ".json").write_text(json.dumps(j))
    finally:
        q12.ARMS, q12.TAIL = saved


def spec(rng, tokens, rounds, mode, ms):
    return {"commit_mode": mode, "gemv_shared": ck.SHARED, "plain": {"tokens": tokens, "steps": pw4.N - 1, "decode_ms": 10.0 * (pw4.N - 1)},
            "spec": {"tokens": tokens, "decode_ms": ms * (pw4.N - 1), "prefill_ms": 5.0,
                     "rounds": [dict(r, draft_ms=1.0, verify_ms=2.0, commit_ms=3.0) for r in rounds]}}


class Check(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.q, self.r8, self.q13 = (os.path.join(self.d, x) for x in ("q", "r8", "q13"))
        for x in (self.q, self.r8, self.q13):
            os.makedirs(x, exist_ok=True)
        rng = random.Random(5)
        lines = ["K selftest"]
        Path(self.q, "K_selftest.log").write_text("PASS  something\n")
        for mode in ("X", "Y"):
            for plan in ck.PLANS:
                txn_dir(os.path.join(self.q, "%s_%s" % (mode, plan)), mode, plan, rng)
                lines += ["%s %s %s peak 100 MiB" % (mode, plan, p) for p in q12.PROMPTS]
        for p in pw4.R_PROMPTS:
            for e in pw4.R_FILES:
                b = bytes(rng.randrange(256) for _ in range(32))
                Path(self.q, "R_%s.%s" % (p, e)).write_bytes(b)
                Path(self.r8, "%s.%s" % (p, e)).write_bytes(b)
            lines.append("R %s" % p)
        for p in pw4.PROMPTS:
            tokens = [rng.randrange(100) for _ in range(pw4.N)]
            rounds = [{"pos": 3, "anchor": 1, "drafts": [2, 3], "accepted": 1, "bonus": 4}]
            Path(self.q13, "S_%s.json" % p).write_text(json.dumps({"plain": {"tokens": tokens}, "spec": {"rounds": rounds}}))
            for k in range(1, ck.ROUNDS + 1):
                for a, mode in ck.ARMS.items():
                    ms = 8.0 if a == "replay" else 7.0
                    Path(self.q, "S_%s_%s_r%d.json" % (p, a, k)).write_text(json.dumps(spec(rng, tokens, rounds, mode, ms)))
                    lines.append("S %s %s r%d" % (p, a, k))
        self.status = "".join("2026-12-06T00:00:00Z %s rc=0%s: ok\n" % ((x, "") if "peak" not in x else (x.split(" peak")[0], " peak 100 MiB")) for x in lines)
        Path(self.q, "STATUS").write_text(self.status)

    def tearDown(self):
        shutil.rmtree(self.d)

    def check(self):
        return ck.check(self.q, self.r8, self.q13, "0")

    def jedit(self, path, fn):
        j = json.loads(Path(path).read_text())
        fn(j)
        Path(path).write_text(json.dumps(j))

    def test_legal(self):
        r = self.check()
        self.assertEqual(r["verdict"], "PASS", json.dumps(r["errors"])[:3000])
        self.assertAlmostEqual(r["gains"]["a1"]["median"], 0.125)

    def test_state_row_off(self):
        path = Path(self.q, "X_t2", "s.txn.rows.f32")
        b = bytearray(path.read_bytes())
        b[5] ^= 1
        path.write_bytes(bytes(b))
        r = self.check()
        self.assertEqual(r["verdict"], "FAIL")
        self.assertTrue(any(e.startswith("X t2_s: txn:") for e in r["errors"]["transaction"]), r["errors"]["transaction"])
        self.assertTrue(any(e.startswith("Y t2_s:") and "not the state-only's" in e for e in r["errors"]["transaction"]))

    def test_fault_not_caught(self):
        src = Path(self.q, "X_b", "l.txn.rows.f32").read_bytes()
        Path(self.q, "X_b", "l.overrun.rows.f32").write_bytes(src)
        self.jedit(Path(self.q, "X_b", "l.json"), lambda j: j["arms"]["overrun"].update(
            rows_differing=0, tail_equal=[True] * ck.TAIL, rounds=[dict(r, rows_equal=[True] * len(r["rows_equal"])) for r in j["arms"]["overrun"]["rounds"]]))
        r = self.check()
        self.assertEqual(r["verdict"], "FAIL")
        self.assertTrue(any("X b_l: overrun: fault StateOverrun not caught" in e for e in r["errors"]["transaction"]), r["errors"]["transaction"])

    def test_commit_mode_and_ledger(self):
        self.jedit(Path(self.q, "X_t3", "l.json"), lambda j: j.update(commit_mode="Replay"))
        self.jedit(Path(self.q, "X_b", "s.json"), lambda j: j["memory"].update(ledger=[]))
        r = self.check()
        self.assertEqual(r["verdict"], "FAIL")
        e = r["errors"]["transaction"]
        self.assertIn("X t3_l: commit_mode 'Replay', want StateOnly", e)
        self.assertTrue(any(x.startswith("X b_s: ledger txn_record None") for x in e), e)

    def test_regression(self):
        Path(self.q, "R_p2.layers.f32").write_bytes(b"x")
        self.assertEqual(self.check()["verdict"], "FAIL")

    def test_spec_rounds_and_mode(self):
        self.jedit(Path(self.q, "S_a3_state_r2.json"), lambda j: j["spec"]["rounds"][0].update(accepted=0))
        self.jedit(Path(self.q, "S_l_replay_r4.json"), lambda j: j.update(commit_mode="StateOnly"))
        r = self.check()
        self.assertEqual(r["verdict"], "FAIL")
        self.assertIn("S_a3_state_r2: rounds differ from Q4-13's", r["errors"]["output"])
        self.assertTrue(any(x.startswith("S_l_replay_r4: commit_mode") for x in r["errors"]["output"]))

    def test_no_benefit(self):
        for k in range(1, ck.ROUNDS + 1):
            self.jedit(Path(self.q, "S_a2_state_r%d.json" % k), lambda j: j["spec"].update(decode_ms=7.9 * (pw4.N - 1)))
        r = self.check()
        self.assertEqual((r["verdict"], r["speed_pass"]), ("NO_BENEFIT", False))

    def test_missing_run_line(self):
        Path(self.q, "STATUS").write_text(self.status.replace(" Y t3 l rc=0", " Y t3 l rc=1"))
        r = self.check()
        self.assertEqual((r["verdict"], r["runs"]["nonzero"]), ("FAIL", ["Y t3 l"]))


if __name__ == "__main__":
    unittest.main()

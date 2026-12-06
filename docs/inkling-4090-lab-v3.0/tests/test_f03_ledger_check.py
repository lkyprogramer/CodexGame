import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "q4"))
import f03_ledger_check as fc  # noqa: E402


def ledger(cap, tmax, snap):
    e = fc.expected(cap, tmax, snap)
    rows = [{"name": n, "planned": b, "allocated": b} for n, b in e.items()]
    used = [{"mark": "context", "used": 400 * fc.MIB}, {"mark": "weights", "used": 22_100 * fc.MIB},
            {"mark": "session", "used": 22_400 * fc.MIB}, {"mark": "end", "used": 22_470 * fc.MIB}]
    return {"total": 24_564 * fc.MIB, "used": used, "weight_bytes": 21_702 * fc.MIB, "workspace_estimate": 90 * fc.MIB,
            "ledger": rows, "ledger_match": True, "state_allocated": sum(e.values())}


class Check(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        self.q, self.r8 = t / "q", t / "r8"
        self.q.mkdir()
        self.r8.mkdir()
        self.js = {}
        for i, p in enumerate(("p1", "p2", "p3")):
            for e in fc.R_FILES:
                (self.r8 / ("%s.%s" % (p, e))).write_bytes(bytes([i]) * 64)
                (self.q / ("r_%s.%s" % (p, e))).write_bytes(bytes([i]) * 64)
            self.js["r_" + p] = {"capacity": 8192, "tokens": list(range(20 + i)), "nonfinite": {"logits": 0}, "memory": ledger(8192, 20 + i, False)}
        for c in (16384, 57344):
            self.js["c_%d" % c] = {"capacity": c, "tokens": list(range(20)), "nonfinite": {"logits": 0, "layers": 0}, "memory": ledger(c, 20, False)}
        self.js["t_s"] = {"capacity": 8192, "tmax": 128, "ok": True, "arms": {"txn": {"pass": True, "rows_differing": 0}}, "memory": ledger(8192, 128, True)}
        self.status = "".join("2026-12-06T00:00:00Z %s rc=0: ok\n" % l for l in fc.RUNS.values())

    def tearDown(self):
        self.tmp.cleanup()

    def run_check(self, js=None, status=None, rcs="0"):
        for k, v in (js or self.js).items():
            (self.q / (k + ".json")).write_text(json.dumps(v))
        (self.q / "STATUS").write_text(self.status if status is None else status)
        return fc.check(str(self.q), str(self.r8), rcs)

    def test_release_constants(self):
        # Pinned to the Rust memory tests (release_plans, plan_states_and_snapshot), not to this module's formula.
        e = fc.expected(8192, 128, True)
        self.assertEqual(e["qsa_kv"], 10_240 * 2 * 8192)
        self.assertEqual(e["gdn_state"], 60 * fc.MIB)
        self.assertEqual(e["txn_snapshot"], 66_158_592)
        self.assertEqual(e["ple_history"], 294_912)
        long = fc.expected(204_800, 1024, False)
        self.assertEqual(long["indexer_raw_ring"], 10 * 1027 * 128 * 4)
        self.assertEqual(long["indexer_scores"], 163 * 51_200 * 4)
        self.assertEqual(long["indexer_block_keys"], 250 * fc.MIB)

    def test_legal(self):
        r = self.run_check()
        self.assertEqual(r["verdict"], "PASS", r["errors"])
        self.assertEqual(fc.SNAPSHOT, 66_158_592)
        self.assertIn("slope_bytes_per_token", r["report"])
        # 300 MiB session delta minus the state without the snapshot (allocated later, by the first verify).
        t = r["report"]["t_s"]
        self.assertAlmostEqual(t["session_outside_ledger_mib"], 300.0 - (t["state_mib"] - fc.SNAPSHOT / fc.MIB), delta=0.1)

    def test_breaks(self):
        def mutate(f):
            js = copy.deepcopy(self.js)
            f(js)
            return js

        def both(js, run, name, delta):
            for row in js[run]["memory"]["ledger"]:
                if row["name"] == name:
                    row["planned"] += delta
                    row["allocated"] += delta
            js[run]["memory"]["state_allocated"] += delta

        cases = {
            "planned != allocated": mutate(lambda js: js["r_p1"]["memory"]["ledger"][0].update(planned=1)),
            "ledger and session agree on a wrong size": mutate(lambda js: both(js, "c_57344", "indexer_scores", 4)),
            "item missing": mutate(lambda js: js["c_16384"]["memory"]["ledger"].pop()),
            "snapshot missing": mutate(lambda js: js["t_s"]["memory"]["ledger"].pop()),
            "ledger_match false": mutate(lambda js: js["r_p2"]["memory"].update(ledger_match=False)),
            "sum": mutate(lambda js: js["r_p3"]["memory"].update(state_allocated=1)),
            "mark missing": mutate(lambda js: js["r_p3"]["memory"]["used"].pop()),
            "capacity": mutate(lambda js: js["c_57344"].update(capacity=57348)),
            "non-finite": mutate(lambda js: js["c_16384"]["nonfinite"].update(layers=1)),
            "fault arm": mutate(lambda js: js["t_s"]["arms"].update(gdn={"pass": False})),
            "txn failed": mutate(lambda js: js["t_s"]["arms"]["txn"].update(rows_differing=1)),
        }
        for what, js in cases.items():
            self.assertEqual(self.run_check(js)["verdict"], "FAIL", what)
        self.assertEqual(self.run_check()["verdict"], "PASS")
        self.assertEqual(self.run_check(status=self.status.replace("C 57344 rc=0", "C 57344 rc=1"))["verdict"], "FAIL")
        self.assertEqual(self.run_check(rcs="1")["verdict"], "FAIL")
        (self.q / "r_p2.stepwise.f32").write_bytes(b"x" * 64)
        self.assertEqual(self.run_check()["verdict"], "FAIL")


if __name__ == "__main__":
    unittest.main()

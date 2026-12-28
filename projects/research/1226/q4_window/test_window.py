"""Run in the masked CPU staging directory. No production control or live HTTP calls."""
import fcntl
from contextlib import contextmanager, redirect_stdout
import io
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gates
import lab_window as w
import plan
import trial


class Offline(unittest.TestCase):
    def setUp(self):
        self.assertEqual(os.environ.get("CUDA_VISIBLE_DEVICES"), "")
        self.assertEqual(os.environ.get("NVIDIA_VISIBLE_DEVICES"), "void")
        capture = redirect_stdout(io.StringIO())
        capture.__enter__()
        self.addCleanup(capture.__exit__, None, None, None)
        work = tempfile.TemporaryDirectory(dir=plan.HERE)
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.lease = self.root / "maintenance"
        self.owner = self.lease / "owner"
        self.run = self.root / "run"
        self.peer = self.root / "peer.lock"
        self.peer.touch()
        self.calls = []
        self.mock(w, LEASE=self.lease, OWNER=self.owner, RUN=self.run, PEER_LOCK=self.peer,
                  WINDOWS=self.root / "windows.log", service=self.calls.append,
                  admission=lambda: 88, restore=self.restore, guard=lambda path: None,
                  run_child=lambda *a: self.calls.append("work"))
        self.mock(trial, RUN=self.run, request=self.no_network)
        for sig in (signal.SIGINT, signal.SIGTERM):
            self.addCleanup(signal.signal, sig, signal.getsignal(sig))

    def no_network(self, *args, **kwargs):
        self.fail("unexpected network activity")

    def mock(self, target, **kw):
        m = patch.multiple(target, **kw)
        m.start()
        self.addCleanup(m.stop)

    def restore(self):
        self.calls.append("restore")
        self.assertTrue(self.owner.exists())
        return 99

    def status(self):
        return json.loads((self.run / "window.json").read_text())

    def test_normal(self):
        w.window({}, "pin")
        self.assertEqual(self.calls, ["stop", "work", "restore"])
        self.assertFalse(self.lease.exists())
        self.assertTrue(self.status()["restored"])
        self.assertEqual(self.status()["result"], "WORKLOAD_COMPLETE")
        with self.assertRaises(FileExistsError):
            w.window({}, "pin")
        self.assertEqual(self.calls.count("stop"), 1)

    def test_foreign_marker(self):
        self.lease.mkdir()
        self.owner.write_text("other")
        with self.assertRaises(FileExistsError):
            w.window({}, "pin")
        self.assertEqual(self.owner.read_text(), "other")
        self.assertEqual(self.calls, [])

    def test_peer_flock(self):
        with self.peer.open("a") as lock, patch.object(w, "admission", real_admission):
            fcntl.flock(lock, fcntl.LOCK_EX)
            with self.assertRaises(BlockingIOError):
                w.window({}, "pin")
        self.assertFalse(self.lease.exists())
        self.assertEqual(self.calls, [])

    def test_activity_cancels_admission(self):
        with patch.object(w, "admission", real_admission), patch.dict(
                os.environ, CUDA_VISIBLE_DEVICES="0", NVIDIA_VISIBLE_DEVICES="all"), \
                patch.object(w, "free_ports"), patch.object(w, "production", return_value=44), \
                patch.object(w, "devices", return_value={44}), patch.object(w.time, "sleep"), \
                patch.object(w, "quiet_state", side_effect=[1, 2]):
            with self.assertRaisesRegex(gates.Blocked, "production activity"):
                w.window({}, "pin")
        self.assertEqual(self.calls, [])
        self.assertFalse(self.lease.exists())
        self.assertFalse(self.run.exists())

    def test_failed_stop_still_restores(self):
        with patch.object(w, "service", side_effect=subprocess.TimeoutExpired("stop", 120)):
            with self.assertRaises(subprocess.TimeoutExpired):
                w.window({}, "pin")
        self.assertEqual(self.calls, ["restore"])
        self.assertTrue(self.status()["restored"])
        self.assertFalse(self.lease.exists())

    def test_term_restores(self):
        with patch.object(w, "run_child", side_effect=lambda *args: w.interrupted(signal.SIGTERM, None)):
            with self.assertRaisesRegex(gates.Blocked, "interruption"):
                w.window({}, "pin")
        self.assertEqual(self.calls, ["stop", "restore"])
        self.assertEqual(self.status()["result"], "FAILED")
        self.assertFalse(self.lease.exists())

    def test_driver_fault_retains_marker(self):
        with patch.object(w, "guard", side_effect=w.DriverError("guard")):
            with self.assertRaises(w.DriverError):
                w.window({}, "pin")
        self.assertEqual(self.calls, ["stop", "work", "restore"])
        self.assertTrue(self.status()["restored"])
        self.assertTrue(self.owner.exists())

    def test_recovery_fault_retains_marker(self):
        with patch.object(w, "restore", side_effect=gates.Blocked("not ready")):
            with self.assertRaisesRegex(gates.Blocked, "not ready"):
                w.window({}, "pin")
        self.assertFalse(self.status()["restored"])
        self.assertEqual(self.status()["recovery_error"], "not ready")
        self.assertTrue(self.owner.exists())

    def test_recovery_observes_before_retrying(self):
        for states, expected_starts in [(["inactive", "activating", "active"], 1),
                                        (["inactive", "failed", "active"], 2)]:
            with patch.object(w, "prop", side_effect=states), patch.object(w.time, "sleep"), \
                    patch.object(w, "service", side_effect=subprocess.TimeoutExpired("start", 120)) as service, \
                    patch.object(w, "devices", side_effect=[set()] * expected_starts + [{99}]), \
                    patch.object(w, "output", return_value="512"), patch.object(w, "verify"), \
                    patch.object(w, "free_ports"), patch.object(trial, "healthy", return_value=True), \
                    patch.object(w, "production", return_value=99):
                self.assertEqual(real_restore(), 99)
                self.assertEqual(service.call_count, expected_starts)

    def test_recovery_waits_for_lab_release(self):
        with patch.object(w, "prop", side_effect=["inactive"] * 3 + ["active"]), \
                patch.object(w.time, "sleep") as sleep, patch.object(w, "production", return_value=99), \
                patch.object(w, "devices", side_effect=[{501}, set(), set(), {99}]), \
                patch.object(w, "output", side_effect=["21000", "256"]), patch.object(w, "verify"), \
                patch.object(w, "free_ports"), patch.object(trial, "healthy", return_value=True):
            self.assertEqual(real_restore(), 99)
            self.assertEqual(self.calls, ["start"])
            self.assertEqual(sleep.call_count, 3)

    def test_real_process_group_timeout(self):
        # A sleeping CPU process stands in for the lab server. No real service calls.
        self.run.mkdir()
        def dummy(*args):
            proc = subprocess.Popen([sys.executable, "-IB", "-c", "import time; time.sleep(20)"])
            (self.run / "pids").write_text(f"{os.getpid()} {proc.pid}")
            proc.wait()
        with patch.object(trial, "run", dummy), patch.object(w, "TARGET_MAX", .4):
            with self.assertRaisesRegex(gates.Blocked, "targeted timeout"):
                real_child({}, time.monotonic())
        parent, child = map(int, (self.run / "pids").read_text().split())
        for pid in (parent, child):
            state = Path(f"/proc/{pid}/stat")
            if state.exists():
                self.assertEqual(state.read_text().split()[2], "Z")

    def test_failed_target_skips_replay(self):
        with patch.object(trial, "targeted", side_effect=gates.Blocked("failed")), \
                patch.object(trial, "replay") as replay:
            with self.assertRaises(gates.Blocked):
                trial.run({}, None, time.monotonic() + 9999)
            replay.assert_not_called()

    def test_full_schedule_and_switches(self):
        self.run.mkdir()
        starts = []

        @contextmanager
        def server(root, block, binary, flag, frozen, idle):
            starts.append((root.name, block, binary, flag))
            yield root / block

        def client(args, log, out, lengths):
            self.assertTrue((self.run / "target.json").exists())
            out.write_text(json.dumps(dict(status=200, i=0, out=6, want=6, cached=0)) + "\n")

        def fake_trace(path, count, ordered):
            suite = path.parent.name
            modes = {"parity": ["spec", "spec-sampled", "spec", "spec"],
                     "merge": ["spec"] * 18 + ["spec-sampled"] * 3,
                     "prefill": ["spec"] * 7, "replay": ["spec"]}[suite]
            self.assertEqual(len(modes), count)
            rows = [(i, i, 6, mode, "length", 0, 6) for i, mode in enumerate(modes)]
            spans = [dict(mode=m, multiple=True, hits=10, reuse=0, prompt=100) for m in modes]
            if suite == "prefill":
                spans[-2].update(prompt=204800, prefill=1000, marks=25)
                spans[-1].update(reuse=16384, path="mark")
            if suite == "parity":
                spans[-1].update(reuse=12288, path="mark")
            return str(path), rows, spans

        with patch.object(trial, "kernel", return_value=10), patch.object(trial, "server", server), \
                patch.object(trial, "parity"), patch.object(trial, "prefill"), \
                patch.object(trial, "mix", return_value=dict(elapsed_s=4)), \
                patch.object(trial, "inspect", fake_trace), patch.object(trial, "run_client", client), \
                patch.object(trial, "COUNT", 1), patch.object(trial, "source_contract", return_value=[6]), \
                patch.object(trial, "digest", return_value=plan.FIXED[plan.SOURCE]):
            trial.run({}, None, time.monotonic() + 9900)
        expected = [("parity", b, b, None) for b in ("legacy", "control", "trials")]
        for suite, flag in (("prefill", plan.PF), ("merge", plan.MERGE), ("replay", plan.PF)):
            expected.extend((suite, b, "trials", f) for b, f in
                            [("1.A", None), ("2.B", flag), ("3.B", flag), ("4.A", None)])
        self.assertEqual(starts, expected)

    def test_health_and_sample_contract(self):
        models = json.dumps({"data": [{"id": plan.NAME, "max_model_len": 206848}]}).encode()
        with patch.object(trial, "request", side_effect=[(200, b"ready"), (200, b"ok"), (200, models)]):
            self.assertTrue(trial.healthy(plan.PORT))
        with patch.object(trial, "request", return_value=(503, b"busy")):
            self.assertFalse(trial.healthy(plan.PORT))
        data = dict(choices=[dict(finish_reason="length")],
                    usage=dict(completion_tokens=48, prompt_tokens=3,
                               prompt_tokens_details=dict(cached_tokens=0)))
        with patch.object(trial, "request", return_value=(200, json.dumps(data))) as call:
            trial.complete([8, 7, 6], sample=True)
            self.assertEqual(call.call_args.args[2]["top_k"], 20)
            trial.complete([8, 7, 6], sample=True, barrier=trial.threading.Barrier(1))
            self.assertEqual(call.call_args.args[2]["top_k"], 1)

    def test_budget_skips_replay(self):
        with patch.object(trial, "targeted"), patch.object(trial, "replay") as replay:
            with self.assertRaisesRegex(gates.Blocked, "too little time"):
                trial.run({}, None, time.monotonic() + plan.FULL_MIN - 1)
            replay.assert_not_called()
        self.assertEqual(plan.WINDOW, 10800)
        self.assertEqual(plan.TARGET_MAX + plan.FULL_MIN + plan.RESERVE, plan.WINDOW)

    def test_arms(self):
        arms = []
        def record(ids, n=48, sample=False, barrier=None):
            arms.append((len(ids), sample, ids))
            return 16384 if len(ids) == 16516 else 0
        with patch.object(trial, "complete", record):
            trial.prefill()
        self.assertEqual([n for n, _, _ in arms], [8448, 8449, 8450, 8451, 32769, 204800, 16516])
        self.assertEqual(arms[-1][2][:16387], arms[-2][2][:16387])
        self.assertNotEqual(arms[-1][2][16387], arms[-2][2][16387])
        self.assertEqual(sum(n == 204800 for n, _, _ in arms), 1)

    def test_clean_single_switch(self):
        with patch.dict(os.environ, ASTRAL_Q4_PF_LAST_STATE="1", ASTRAL_GPU_GREEDY="0"):
            e = plan.environment(self.root / "unused", plan.MERGE, cpu=True)
            self.assertNotIn(plan.PF, e)
            self.assertNotIn("ASTRAL_GPU_GREEDY", e)
            self.assertEqual(e[plan.MERGE], "1")
            self.assertEqual(e["CUDA_VISIBLE_DEVICES"], "")

    def test_checkpoint_contract(self):
        long = dict(prompt=204800, reuse=0, prefill=81, marks=25, path="cold")
        branch = dict(prompt=16516, reuse=16384, path="mark")
        self.assertEqual(gates.compare_target("prefill", [], [long, branch], None)["branch_cached"], 16384)
        with self.assertRaises(gates.Blocked):
            gates.compare_target("prefill", [], [long, {**branch, "reuse": 8192}], None)
        with self.assertRaises(gates.Blocked):
            gates.compare_target("prefill", [], [long, {**branch, "path": "rewind"}], None)

    def test_error_while_client_running(self):
        out = self.root / "response"
        record = dict(i=0, status=500, out=None, want=1)
        out.write_text(json.dumps(record) + "\n")
        with (self.root / "log").open("wb") as log:
            with self.assertRaisesRegex(gates.Blocked, "failed replay response"):
                trial.run_client([sys.executable, "-IB", "-c", "import time; time.sleep(20)"],
                                 log, out, [1])
            out.write_text(json.dumps(dict(record, status=200, out=1)) + "\n")
            trial.run_client([sys.executable, "-IB", "-c", "pass"], log, out, [1])
            with self.assertRaisesRegex(gates.Blocked, "incomplete replay client"):
                trial.run_client([sys.executable, "-IB", "-c", "pass"], log, out, [1, 1])

    def test_degraded_and_incomplete(self):
        self.assertNotIn("b_over_a", gates.paired(100, 90, 90, 108))
        self.assertAlmostEqual(gates.paired(100, 102, 102, 100)["b_over_a"], 1.02)
        row = ("p", "t", 2, "spec", "length", 0, 6)
        for changed in [[], [("p", "other", *row[2:])], [(*row[:-1], 7)]]:
            with self.assertRaises(gates.Blocked):
                gates.equal([row], changed)
        with self.assertRaises(gates.Blocked):
            gates.compare_target("hybrid", [row], [dict(mode="spec", multiple=True)], None)
        with self.assertRaises(gates.Blocked):
            gates.compare_target("prefill", [row], [dict(prompt=204800, reuse=1024, prefill=2)], None)

    def test_concurrent_order(self):
        rows = [(i, i * 2, 2, "spec", "length", 0, 6) for i in range(21)]
        spans = [dict(mode=m, multiple=True, hits=10)
                 for m in ["spec"] * 18 + ["spec-sampled"] * 3]
        result = trial.compare_mix(rows[:17][::-1] + rows[17:19][::-1] + rows[19:][::-1], spans, rows)
        self.assertEqual(result["hybrid"]["member_rounds"], 20)
        spans[-1]["multiple"] = spans[-2]["multiple"] = False
        with self.assertRaises(gates.Blocked):
            trial.compare_mix(rows, spans, rows)


real_admission, real_child, real_restore = w.admission, w.run_child, w.restore

if __name__ == "__main__":
    unittest.main(verbosity=2)

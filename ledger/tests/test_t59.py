"""T59 verdict and Bash driver checks with real loopback listeners and archived client outputs."""
import hashlib
import os
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

PKG = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PKG / "tools" / "t59"))
import t59_verdict as tv

SCRIPT = PKG / "tools/t59/t59.sh"
RES = PKG / "tools/t59/results"

SERVER = """
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

home = Path.home()
arm = Path(sys.argv[0]).name.rsplit("-", 1)[1]
mode = "plain" if "--no-draft" in sys.argv else "draft"
cell = f"{arm}-{mode}"
print("prefill environment=" + os.environ.get("ASTRAL_PREFILL_LOG", "disabled"), flush=True)
if cell == os.environ["NOSERVER"]:
    if os.environ["STALE"] == "models":
        (home / "cand-starting").touch()
        deadline = time.monotonic() + 5
        while not (home / "stale-proved").exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        time.sleep(0.15)
    sys.exit(42)

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/v1/models":
            self.send_error(404)
            return
        body = json.dumps({"object":"list", "data":[{"id":cell, "object":"model"}]}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

class Server(HTTPServer):
    allow_reuse_address = True

with Server(("127.0.0.1", int(sys.argv[sys.argv.index("--port") + 1])), Handler) as server:
    print(f"bound port={server.server_port}", flush=True)
    server.timeout = 0.05
    while not (home / (cell + "-exit")).exists():
        server.handle_request()
sys.exit(43)
"""

CLIENT = """
import json
import os
import re
import sys
import time
import urllib.request
from pathlib import Path

url = sys.argv[1] + "/v1/models"
with urllib.request.urlopen(url, timeout=2) as response:
    mode = json.load(response)["data"][0]["id"]
test = Path(sys.argv[0]).stem
if test == "t59_protocol_http":
    assert mode.startswith("cand-"), mode
    flags = dict(zip(sys.argv[2::2], sys.argv[3::2]))
    assert flags["--mode"] == ("plain" if mode.endswith("-plain") else "spec"), flags
    assert "prefill environment=1" in Path(flags["--prefill-log"]).read_text()
    checks = ["nested_tool_keys", "thinking_budget", "half_close", "rst_prefill"]
    how = os.environ["HOW"] if mode + "-protocol" == os.environ["CELL"] else ""
    if how == "silent":
        sys.exit(0)
    if how == "item":
        checks[-1] = checks[0]
    for check in checks:
        print(f"PASS {check}: stub acceptance fixture")
    print("T59_PROTOCOL PASS (0 failures)")
    sys.exit(int(how == "rc"))
test = {"t59b_http":"t59b", "t59_http":"t59a", "t50_http":"t50"}[test]
cell = f"{mode}-{test}"
text = (Path(os.environ["RES"]) / (cell + ".txt")).read_text()
status = int(cell.startswith("base-") and test == "t59b")
if cell == os.environ["CELL"]:
    how = os.environ["HOW"]
    if how in ("item", "quiet"):
        damaged, n = re.subn(r"(?<![A-Za-z])True(?![A-Za-z])", "False", text, count=1)
        assert n == 1 and damaged != text, cell
        text = damaged
        status = int(how == "item")
    elif how == "rc":
        status = 1
    elif how == "empty":
        sys.exit(1)
    elif how == "silent":
        sys.exit(0)
    elif how == "pass":
        text = text.replace("False", "True")
        status = 0
    elif how == "server exits":
        (Path.home() / (mode + "-exit")).touch()
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            try:
                with urllib.request.urlopen(url, timeout=0.25):
                    time.sleep(0.01)
            except OSError:
                break
        else:
            sys.exit("fixture server did not exit")
print(text, end="")
sys.exit(status)
"""


def put(p, text):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    p.chmod(p.stat().st_mode | stat.S_IXUSR)


class StaleModels(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def do_GET(self):
        if self.path != "/v1/models":
            self.send_error(404)
            return
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b'{"object":"list","data":[{"id":"cand-plain","object":"model"}]}')


def run(cell="", how="", noserver="", stale=False, build="", testfail="", guard=0,
        same=False, args=("d735c91", "cbfeb12"), prebuilt=None, used_ports=None):
    with tempfile.TemporaryDirectory(prefix="t59h") as tmp:
        home = Path(tmp)
        lab = home / "inkling-lab-v3"
        put(lab / "env.sh", 'export LAB="$HOME/inkling-lab-v3" MODELS="$HOME/models"; guard() { return %d; }\n' % guard)
        if prebuilt is None:
            script = SCRIPT
            tools = lab / "pkg/tools"
        else:
            tools = home / "test checkout/tools"
            script = tools / "t59/t59.sh"
            put(script, SCRIPT.read_text())
            latest = lab / "runs/t59/LATEST"
            put(latest, "historical run sentinel\n")
            put(lab / "pkg/tools/t59/t59_runner.py", 'raise RuntimeError("shared checkout was used")\n')
        for relative in ("t59/t59_runner.py", "t59/t59_verdict.py"):
            path = tools / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.symlink_to(PKG / "tools" / relative)
        for relative in ("t59/t59b_http.py", "t59/t59_http.py", "t50/t50_http.py", "t59/t59_protocol_http.py"):
            put(tools / relative, CLIENT)
        binaries = {}
        for arm, commit in (("base", "d735c91"), ("cand", "cbfeb12")):
            if prebuilt is None:
                target = lab / "scratch/t59" / arm / "target/release/astral"
                target.parent.mkdir(parents=True)
                (lab / "scratch/t59" / (arm + ".commit")).write_text(commit + "\n")
            else:
                target = home / "frozen inputs" / ("astral-" + arm)
            put(target, "#!%s\n# %s\nimport time\n" % (sys.executable, "" if same else arm) + SERVER)
            binaries[arm] = target
        if prebuilt is not None:
            directory = home / "isolated evidence"
            prebuilt_args = ["--prebuilt", str(directory)]
            for arm, commit in (("base", tv.BASE_COMMIT), ("cand", "cbfeb12")):
                file = binaries[arm]
                prebuilt_args.extend((prebuilt.get(arm + "_commit", commit), str(file),
                                      prebuilt.get(arm + "_sha", hashlib.sha256(file.read_bytes()).hexdigest())))
            args = prebuilt_args
        put(home / "bin/cargo", """#!/bin/bash
[ "$BUILD" = "$(basename "$PWD")" ] && exit 101
[ "$TESTFAIL" = "$(basename "$PWD")" ] && [ "$1" = test ] && exit 101
exit 0
""")
        python = lab / "venv/bin/python"
        python.parent.mkdir(parents=True)
        python.symlink_to(sys.executable)
        while True:
            with socket.socket() as check:
                check.bind(("127.0.0.1", 0))
                port = check.getsockname()[1]
            if used_ports is None or port not in used_ports:
                break
        if used_ports is not None:
            used_ports.add(port)
        if prebuilt is not None:
            put(home / "bin/cargo", '#!/bin/bash\ntouch "$HOME/cargo-was-called"\nexit 101\n')
        env = dict(os.environ, HOME=str(home), PATH="%s:%s" % (home / "bin", os.environ["PATH"]), RES=str(RES),
                   CELL=cell, HOW=how, NOSERVER=noserver, STALE=str(stale), BUILD=build, TESTFAIL=testfail,
                   T59_PORT=str(port), T59_READY_TIMEOUT="3", ASTRAL_PREFILL_LOG="parent sentinel")
        stop = threading.Event()
        listened = threading.Event()
        fail = []

        def stale_server():
            try:
                if stale == "models":
                    stage = home / "cand-starting"
                    while not stage.exists():
                        if stop.wait(0.01):
                            return
                with HTTPServer(("127.0.0.1", port), StaleModels) as server:
                    server.timeout = 0.05
                    listened.set()
                    if stale == "models":
                        # Prove that old readiness would see HTTP 200 while its
                        # candidate PID is alive. This is deliberate overlap.
                        with socket.create_connection(("127.0.0.1", port), timeout=2) as check:
                            check.sendall(b"GET /v1/models HTTP/1.1\r\nHost: localhost\r\n\r\n")
                            server.handle_request()
                            reply = check.makefile("rb")
                            assert reply.readline().split()[1] == b"200"
                            assert b"cand-plain" in reply.read()
                            (home / "stale-proved").touch()
                    while not stop.is_set():
                        server.handle_request()
            except Exception as error:
                fail.append(error)
                listened.set()

        thread = threading.Thread(target=stale_server, daemon=True)
        if stale:
            thread.start()
        try:
            if stale is True:
                assert listened.wait(5)
            result = subprocess.run(["/bin/bash", str(script), *args], env=env, capture_output=True, text=True, timeout=45)
        finally:
            stop.set()
            if stale:
                thread.join(timeout=5)
        assert not fail, fail
        assert stale != "models" or (home / "stale-proved").is_file()
        if prebuilt is None:
            directory = Path((lab / "runs/t59/LATEST").read_text().strip())
        else:
            assert latest.read_text() == "historical run sentinel\n"
            assert not (lab / "scratch").exists()
            assert not (home / "cargo-was-called").exists()
        evidence = {path.name: path.read_text()
                    for path in directory.iterdir() if path.suffix in (".txt", ".log")}
        return result.returncode, result.stdout + result.stderr, evidence


class Verdict(unittest.TestCase):
    def broken(self, name, change):
        """Errors of a copy of the archived run in which file name is change(text), or is deleted (None)."""
        with tempfile.TemporaryDirectory() as t:
            for f in RES.iterdir():
                if f.name.endswith(".txt"):
                    shutil.copy(f, t)
            p = Path(t) / name
            new = change(p.read_text())
            p.unlink() if new is None else p.write_text(new)
            return tv.judge(t, archived=True)[1]

    def test_archived_run_passes(self):
        rep, err = tv.judge(RES, archived=True)
        self.assertEqual((len(rep), err), (12, []))

    def test_every_cell_is_required_and_every_check_counts(self):
        for w in tv.ARMS:
            for m in tv.MODES:
                for t in tv.TESTS:
                    n = "%s-%s-%s.txt" % (w, m, t)
                    for change in (lambda s: None, lambda s: "", lambda s: s[:len(s) // 2], lambda s: s + s):
                        self.assertTrue(self.broken(n, change), n)
                    for c in (tv.T59B if t == "t59b" else tv.T50 if t == "t50" else ()):
                        def flip(s, c=c):
                            if t == "t50":
                                return s.replace("%r: True" % c, "%r: False" % c)
                            return s.replace("\nTrue %s\n" % c, "\nX %s\n" % c).replace("\nFalse %s\n" % c, "\nTrue %s\n" % c).replace("\nX %s\n" % c, "\nFalse %s\n" % c)
                        self.assertNotEqual(flip((RES / n).read_text()), (RES / n).read_text(), (n, c))
                        self.assertTrue(self.broken(n, flip), (n, c))

    def test_a_consistent_candidate_failure_is_rejected(self):
        with tempfile.TemporaryDirectory() as t:
            for f in RES.glob("*.txt"):
                shutil.copy(f, t)
            p = Path(t) / "cand-plain-t59b.txt"
            p.write_text(p.read_text().replace("True chat stop stream", "False chat stop stream").replace("T59B True", "T59B False"))
            c = Path(t) / "exit_codes.txt"
            c.write_text(c.read_text().replace("cand plain t59b rc=0", "cand plain t59b rc=1"))
            self.assertEqual(tv.judge(t, archived=True)[1], ["cand plain t59b: failed ['chat stop stream'], expected []"])

    def test_the_base_must_fail_exactly_its_registered_checks(self):
        ok = (RES / "cand-draft-t59b.txt").read_text()
        self.assertTrue(any("expected" in e for e in self.broken("base-draft-t59b.txt", lambda s: ok)))
        self.assertTrue(self.broken("base-draft-t59b.txt", lambda s: s.replace("True stop not reached", "False stop not reached")))
        self.assertTrue(self.broken("base-draft-t59b.txt", lambda s: "Traceback (most recent call last):\nTypeError\n"))

    def test_contradictory_or_incomplete_output_with_exit_0(self):
        self.assertTrue(self.broken("cand-draft-t59a.txt", lambda s: s.replace("T59_HTTP True", "T59_HTTP False")))
        self.assertTrue(self.broken("cand-draft-t59b.txt", lambda s: s.replace("T59B True", "T59B False")))
        self.assertTrue(self.broken("cand-plain-t50.txt", lambda s: s.replace("'seed differs': True, ", "")))
        self.assertTrue(self.broken("cand-plain-t59a.txt", lambda s: s.replace("names ['read_file', 'run_tests']", "names ['run_tests', 'read_file']")))

    def test_an_unregistered_base_is_not_judged(self):
        with tempfile.TemporaryDirectory() as t:
            for f in RES.glob("*.txt"):
                shutil.copy(f, t)
            for m in tv.MODES:
                shutil.copy(RES / ("cand-%s-t59b.txt" % m), Path(t) / ("base-%s-t59b.txt" % m))
            for n, a, b in (("exit_codes.txt", "t59b rc=1", "t59b rc=0"), ("identity.txt", "d735c91", "0000000")):
                (Path(t) / n).write_text((Path(t) / n).read_text().replace(a, b))
            self.assertEqual(tv.judge(t, archived=True)[1], ["identity: no registered expectation for base 0000000"])

    def test_exit_codes_and_identity(self):
        for old, new in (("cand draft t59b rc=0", "cand draft t59b rc=1"), ("cand plain t50 rc=0\n", ""), ("base draft t59b rc=1", "base draft t59b rc=0"),
                         ("cand plain t50 rc=0\n", "cand plain t50 rc=0\ncand plain t50 rc=0\n"), ("cand plain t50 rc=0", "cand plain t51 rc=0"), ("cand draft t50 rc=0", "cand draft t50 rc=")):
            self.assertTrue(self.broken("exit_codes.txt", lambda s: s.replace(old, new)), new)
        lines = (RES / "identity.txt").read_text().splitlines()
        for new in ("", lines[0], lines[0].replace("d735c91", "0000000") + "\n" + lines[1], lines[0] + "\ncand cbfeb12 " + lines[0].split()[2]):
            self.assertTrue(self.broken("identity.txt", lambda s: new), new)
        self.assertTrue(any("binary" in e for e in tv.judge(RES)[1]))   # live mode: the binaries must be there


class EndToEnd(unittest.TestCase):
    def go(self, **kw):
        rc, out, evidence = run(**kw)
        self.assertEqual("T59_PASS" in out, rc == 0, out)
        self.assertEqual(int(evidence["outer_exit_code.txt"]), rc, out)
        return rc, out, evidence

    def test_the_archived_outcome_passes(self):
        rc, out, evidence = self.go()
        self.assertEqual(rc, 0, out)
        self.assertIn("T59_VERDICT PASS (12 cells, 0 errors)", out)
        self.assertIn("T59_PROTOCOL_VERDICT PASS (2/2 cells passed, 0 errors)", out)
        for mode in tv.MODES:
            self.assertIn("prefill environment=disabled", evidence["serve-base-%s.log" % mode])
        rows = evidence["lifecycle.txt"].splitlines()
        self.assertEqual(len(rows), 4)
        for row in rows:
            self.assertRegex(row, r"^(base|cand) (draft|plain) pid=[1-9]\d* ready=1 completed=1 rc=-15$")

    def test_prebuilt_runs_use_checkout_and_distinct_ports(self):
        ports = set()
        for _ in range(2):
            rc, out, evidence = self.go(prebuilt={}, used_ports=ports)
            self.assertEqual(rc, 0, out)
            self.assertIn("T59_VERDICT PASS (12 cells, 0 errors)", out)
            self.assertIn("T59_PROTOCOL_VERDICT PASS (2/2 cells passed, 0 errors)", out)
            self.assertIn("T59_IDENTITY PASS (2 binaries verified)", evidence["identity_check.txt"])
            settings = dict(line.split("=", 1) for line in evidence["run_config.txt"].splitlines())
            self.assertEqual(settings["mode"], "prebuilt")
            self.assertTrue(settings["tools"].endswith("test checkout/tools"), settings)
            self.assertIn(int(settings["port"]), ports)
            for arm in tv.ARMS:
                for mode in tv.MODES:
                    self.assertIn("bound port=" + settings["port"], evidence[f"serve-{arm}-{mode}.log"])
        self.assertEqual(len(ports), 2)

    def test_prebuilt_identifies_bad_inputs_without_starting_a_server(self):
        for options, why in (
            ({"prebuilt": {"base_sha": ""}}, "identity: bad or repeated line"),
            ({"prebuilt": {"cand_sha": "0" * 64}}, "cand SHA-256 does not match the binary"),
            ({"prebuilt": {}, "same": True}, "base and cand are the same binary"),
            ({"prebuilt": {"cand_commit": "d735c91"}}, "base and cand have the same Git commit"),
            ({"prebuilt": {"base_commit": "cbfeb12", "cand_commit": "fffffff"}}, "no registered expectation for base cbfeb12"),
        ):
            with self.subTest(**options):
                rc, out, evidence = self.go(**options)
                self.assertEqual(rc, 2, out)
                self.assertIn(why, out)
                self.assertNotIn("lifecycle.txt", evidence)
                self.assertFalse(any(file.startswith("serve-") for file in evidence), evidence)

    def test_any_candidate_cell_failure_is_nonzero(self):
        for mode in tv.MODES:
            for test in tv.TESTS:
                for how in ("rc", "item"):
                    cell = "cand-%s-%s" % (mode, test)
                    with self.subTest(cell=cell, how=how):
                        rc, _, evidence = self.go(cell=cell, how=how)
                        self.assertNotEqual(rc, 0)
                        if how == "item":
                            self.assertNotEqual(evidence[cell + ".txt"], (RES / (cell + ".txt")).read_text())
                        else:
                            self.assertIn(cell.replace("-", " ") + " rc=1", evidence["exit_codes.txt"])

    def test_other_failures_are_nonzero(self):
        for kw in (dict(cell="cand-draft-t59a", how="empty"), dict(cell="cand-plain-t59b", how="silent"),
                   dict(cell="cand-draft-t50", how="quiet"), dict(cell="base-draft-t59b", how="pass"),
                   dict(cell="base-plain-t59b", how="empty"), dict(cell="base-plain-t50", how="rc"),
                   dict(noserver="cand-plain"), dict(stale=True), dict(noserver="cand-plain", stale=True),
                   dict(same=True), dict(build="cand"), dict(testfail="cand"), dict(build="base"),
                   dict(args=("d735c91", "deadbee")), dict(args=()), dict(guard=1)):
            with self.subTest(**kw):
                self.assertNotEqual(self.go(**kw)[0], 0)

    def test_stale_model_readiness_cannot_substitute_another_listener(self):
        for _ in range(3):
            rc, out, evidence = self.go(noserver="cand-plain", stale="models")
            self.assertNotEqual(rc, 0, out)
            self.assertRegex(out, r"cand plain pid=[1-9]\d* ready=0 completed=0 rc=42")
            self.assertNotIn("cand plain", evidence["exit_codes.txt"])
            self.assertNotIn("T59_VERDICT PASS", out)

    def test_supplemental_cells_are_required_and_have_independent_verdict(self):
        for mode, how in (("plain", "silent"), ("draft", "item"), ("draft", "rc")):
            with self.subTest(mode=mode, how=how):
                rc, out, evidence = self.go(cell=f"cand-{mode}-protocol", how=how)
                self.assertNotEqual(rc, 0, out)
                self.assertIn("T59_VERDICT PASS (12 cells, 0 errors)", out)
                self.assertIn("T59_PROTOCOL_VERDICT FAIL (1/2 cells passed, 1 errors)", out)
                self.assertIn(f"cand {mode} rc={int(how == 'rc')}", evidence["protocol_exit_codes.txt"])

    def test_successful_client_cannot_mask_server_exit(self):
        rc, out, evidence = self.go(cell="cand-plain-t50", how="server exits")
        self.assertNotEqual(rc, 0, out)
        self.assertIn("cand plain t50 rc=0", evidence["exit_codes.txt"])
        self.assertRegex(out, r"cand plain pid=[1-9]\d* ready=1 completed=0 rc=43")
        self.assertIn("T59_VERDICT FAIL (12 cells, 1 errors)", out)


if __name__ == "__main__":
    unittest.main()

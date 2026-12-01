"""T59 acceptance: t59_verdict.py on the archived run and on broken copies of it, and t59.sh end to
end with stub cargo, curl, server and clients (the clients replay the archived outputs)."""
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PKG = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PKG / "tools" / "t59"))
import t59_verdict as tv

SCRIPT = PKG / "tools/t59/t59.sh"
RES = PKG / "tools/t59/results"


def put(p, text):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    p.chmod(p.stat().st_mode | stat.S_IXUSR)


def run(pkg, script, cell="", how="", noserver="", stale=False, build="", testfail="", guard=0, same=False, args=("d735c91", "cbfeb12")):
    home = Path(tempfile.mkdtemp(prefix="t59h"))
    try:
        lab = home / "inkling-lab-v3"
        put(lab / "env.sh", 'export LAB="$HOME/inkling-lab-v3" MODELS="$HOME/models"; guard() { return %d; }\n' % guard)
        (lab / "pkg").mkdir(); (lab / "pkg" / "tools").symlink_to(pkg / "tools"); (lab / "runs" / "t59").mkdir(parents=True)
        for w, c in (("base", "d735c91"), ("cand", "cbfeb12")):
            put(lab / "scratch/t59" / w / "target/release/astral", '#!/bin/bash\n# %s\nm=draft; [[ " $* " == *" --no-draft "* ]] && m=plain\nw=${0##*-}\n'
                '[ "$w-$m" = "$NOSERVER" ] && exit 1\ntrap "rm -f $HOME/cell; exit 0" TERM\necho "$w-$m" > "$HOME/cell"\n/bin/sleep 60 & C=$!\ntrap "rm -f $HOME/cell; kill $C; exit 0" TERM\nwait $C\n' % ("" if same else w))
            (lab / "scratch/t59" / (w + ".commit")).write_text(c + "\n")
        put(home / "bin/cargo", '#!/bin/bash\n[ "$BUILD" = "$(basename $PWD)" ] && exit 101\n[ "$TESTFAIL" = "$(basename $PWD)" ] && [ "$1" = test ] && { echo "test result: FAILED"; exit 101; }\n[ "$1" = build ] && echo Finished || echo "test result: ok"\n')
        put(home / "bin/curl", '#!/bin/bash\n[ "$STALE" = 1 ] || [ -f "$HOME/cell" ] || { [ "$STALE" = models ] && [[ "$*" == */v1/models* ]]; }\n')
        put(home / "bin/sleep", '#!/bin/bash\n/bin/sleep 0.02\n')
        put(lab / "venv/bin/python", '#!/bin/bash\n[[ "$2" == *t59_verdict.py ]] && exec %s "$@"\n' % sys.executable +
            'case "$2" in *t59b_http.py) t=t59b;; *t59_http.py) t=t59a;; *t50_http.py) t=t50;; *) exit 99;; esac\n'
            'c="$(cat "$HOME/cell" 2>/dev/null || echo cand-plain)-$t"; f="$RES/$c.txt"; r=0; [[ $c == base-*-t59b ]] && r=1\n'
            'if [ "$c" = "$CELL" ]; then case $HOW in\n'
            '  rc) cat "$f"; exit 1;;\n  item) sed "0,/True/s//False/" "$f"; exit 1;;\n  quiet) sed "0,/True/s//False/" "$f"; exit 0;;\n  empty) exit 1;;\n  silent) exit 0;;\n'
            '  pass) sed "s/False/True/g" "$f"; exit 0;;\nesac; fi\ncat "$f"; exit $r\n')
        env = dict(os.environ, HOME=str(home), PATH="%s:%s" % (home / "bin", os.environ["PATH"]), RES=str(pkg / "tools/t59/results"),
                   CELL=cell, HOW=how, NOSERVER=noserver, STALE={True: "1", False: "0"}.get(stale, stale), BUILD=build, TESTFAIL=testfail)
        r = subprocess.run(["bash", str(script), *args], env=env, capture_output=True, text=True, timeout=120)
        return r.returncode, r.stdout + r.stderr
    finally:
        shutil.rmtree(home, ignore_errors=True)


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
        rc, out = run(PKG, SCRIPT, **kw)
        self.assertEqual("T59_PASS" in out, rc == 0, out)
        return rc, out

    def test_the_archived_outcome_passes(self):
        rc, out = self.go()
        self.assertEqual(rc, 0, out)
        self.assertIn("T59_VERDICT PASS (12 cells, 0 errors)", out)

    def test_any_candidate_cell_failure_is_nonzero(self):
        for m in tv.MODES:
            for t in tv.TESTS:
                for how in ("rc", "item"):
                    self.assertNotEqual(self.go(cell="cand-%s-%s" % (m, t), how=how)[0], 0, (m, t, how))

    def test_other_failures_are_nonzero(self):
        for kw in (dict(cell="cand-draft-t59a", how="empty"), dict(cell="cand-plain-t59b", how="silent"), dict(cell="cand-draft-t50", how="quiet"),
                   dict(cell="base-draft-t59b", how="pass"), dict(cell="base-plain-t59b", how="empty"), dict(cell="base-plain-t50", how="rc"),
                   dict(noserver="cand-plain"), dict(stale=True), dict(noserver="cand-plain", stale=True), dict(noserver="cand-plain", stale="models"), dict(same=True), dict(build="cand"), dict(testfail="cand"),
                   dict(build="base"), dict(args=("d735c91", "deadbee")), dict(args=()), dict(guard=1)):
            self.assertNotEqual(self.go(**kw)[0], 0, kw)


if __name__ == "__main__":
    unittest.main()

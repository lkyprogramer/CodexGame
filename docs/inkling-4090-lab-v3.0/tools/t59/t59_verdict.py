#!/usr/bin/env python3
"""T59 acceptance over a t59.sh run directory. Every cell of {base, cand} x {draft, plain} x {t59b,
t59a, t50} must have an exit code and a complete output. The candidate must pass all of them; the
base must fail exactly the t59b checks registered for its commit (the negative control) and pass the
rest. A missing, repeated, truncated or contradictory result is a failure.
usage: t59_verdict.py RUN_DIR [--archived]   (--archived: the binaries are not in RUN_DIR)"""
import ast
import hashlib
import re
import signal
import sys
from pathlib import Path

ARMS, MODES, TESTS = ("base", "cand"), ("draft", "plain"), ("t59b", "t59a", "t50")
T59B = ("null budget uses max_tokens", "400", "stop across tokens", "stop not reached", "chat stop stream",
        "non-stream disconnect frees the GPU", "stream disconnect frees the GPU")
T50 = ("draft == plain", "seed differs", "greedy == T 0", "sampled != greedy", "no seed: fresh", "greedy after sampling", "400")
# t59b checks a base commit is expected to fail; a base that is not listed here cannot be judged.
BASE_FAILS = {"d735c91": {"null budget uses max_tokens", "400", "stop across tokens", "chat stop stream", "non-stream disconnect frees the GPU"}}


def items(test, text):
    """Check name -> bool for one complete client output; ValueError otherwise."""
    lines = [l for l in text.splitlines() if l.strip()]
    if not lines:
        raise ValueError("no output")
    if test == "t50":
        d = ast.literal_eval(lines[-1]) if len(lines) == 1 else None
        if not isinstance(d, dict) or set(d) != set(T50) or any(type(v) is not bool for v in d.values()):
            raise ValueError("not one complete result line")
        return d
    end = re.fullmatch(r"(T59B|T59_HTTP) (True|False)", lines[-1])
    if not end or (end[1] == "T59B") != (test == "t59b"):
        raise ValueError("no final verdict line")
    if test == "t59a":
        m = [re.fullmatch(r"ids (\[.*\]) names (\[.*\])", l) for l in lines]
        m = [x for x in m if x]
        if len(m) != 1:
            raise ValueError("%d id lines" % len(m))
        ids, names = ast.literal_eval(m[0][1]), ast.literal_eval(m[0][2])
        out = {"ids unique": len(ids) >= 2 and len(set(ids)) == len(ids), "names in order": names[:2] == ["read_file", "run_tests"]}
    else:
        got = [(x[2], x[1] == "True") for x in (re.fullmatch(r"(True|False) (.+)", l) for l in lines) if x]
        if sorted(n for n, _ in got) != sorted(T59B):
            raise ValueError("checks missing, repeated or unknown")
        out = dict(got)
    if all(out.values()) != (end[2] == "True"):
        raise ValueError("final line contradicts the checks")
    return out


def judge(d, archived=False):
    """(report lines, error lines) for a run directory."""
    d, rep, err = Path(d), [], []
    ident = {}
    try:
        for l in (d / "identity.txt").read_text().splitlines():
            w, commit, sha = l.split()
            if w in ident or w not in ARMS or not re.fullmatch("[0-9a-f]{64}", sha):
                raise ValueError("bad line: " + l)
            ident[w] = (commit, sha)
    except (OSError, ValueError) as e:
        err.append("identity: %s" % e)
    if set(ident) != set(ARMS):
        err.append("identity: both arms are required")
    elif ident["base"][1] == ident["cand"][1]:
        err.append("identity: base and cand are the same binary")
    if not archived:
        for w in ident:
            b = d / ("astral-" + w)
            if not b.is_file() or hashlib.sha256(b.read_bytes()).hexdigest() != ident[w][1]:
                err.append("identity: %s does not match the binary" % w)
        lifecycles = set()
        expected = {(w, m) for w in ARMS for m in MODES}
        try:
            for line in (d / "lifecycle.txt").read_text().splitlines():
                entry = re.fullmatch(r"(\w+) (\w+) pid=(\d+) ready=([01]) completed=([01]) rc=(-?\d+|None)", line)
                if not entry or entry.groups()[:2] not in expected - lifecycles:
                    raise ValueError("bad or repeated line: " + line)
                lifecycles.add(entry.groups()[:2])
                if int(entry[3]) == 0 or entry[4] != "1" or entry[5] != "1" or entry[6] != str(-signal.SIGTERM):
                    err.append("lifecycle: unsuccessful instance: " + line)
        except (OSError, ValueError) as e:
            err.append("lifecycle: %s" % e)
        for missing in sorted(expected - lifecycles):
            err.append("lifecycle: missing " + " ".join(missing))
    base = ident.get("base", ("?",))[0]
    if base not in BASE_FAILS:
        err.append("identity: no registered expectation for base %s" % base)
    codes = {}
    try:
        for l in (d / "exit_codes.txt").read_text().splitlines():
            m = re.fullmatch(r"(\w+) (\w+) (\w+) rc=(-?\d+)", l)
            if not m or m.groups()[:3] in codes:
                raise ValueError("bad or repeated line: " + l)
            codes[m.groups()[:3]] = int(m[4])
    except (OSError, ValueError) as e:
        err.append("exit codes: %s" % e)
    cells = [(w, m, t) for w in ARMS for m in MODES for t in TESTS]
    for c in sorted(set(codes) - set(cells)):
        err.append("exit codes: unknown cell " + " ".join(c))
    for c in cells:
        w, mode, t = c
        expect = BASE_FAILS.get(base, set()) if w == "base" and t == "t59b" else set()
        try:
            got = items(t, (d / ("%s-%s-%s.txt" % c)).read_text())
        except (OSError, ValueError, SyntaxError) as e:
            err.append("%s %s %s: %s" % (*c, e)); continue
        failed, rc = {n for n, v in got.items() if not v}, codes.get(c)
        bad = []
        if rc is None:
            bad.append("no exit code")
        elif rc != (1 if failed else 0):
            bad.append("exit code %d contradicts the output" % rc)
        if failed != expect:
            bad.append("failed %s, expected %s" % (sorted(failed), sorted(expect)))
        rep.append("%s %s %s rc=%s failed %d / %d%s" % (*c, rc, len(failed), len(got), " (expected)" if expect and not bad else ""))
        err += ["%s %s %s: %s" % (*c, b) for b in bad]
    return rep, err


def judge_protocol(run):
    """Check two supplemental live results without changing the historical matrix."""
    checks = {"nested_tool_keys", "thinking_budget", "half_close", "rst_prefill"}
    codes, rep, err = {}, [], []
    try:
        for line in (run / "protocol_exit_codes.txt").read_text().splitlines():
            entry = re.fullmatch(r"cand (draft|plain) rc=(-?\d+)", line)
            if not entry or entry[1] in codes:
                raise ValueError("bad or repeated line: " + line)
            codes[entry[1]] = int(entry[2])
    except (OSError, ValueError) as error:
        err.append("protocol exit codes: %s" % error)
    for mode in MODES:
        label = "cand %s protocol" % mode
        try:
            lines = (run / ("cand-%s-protocol.txt" % mode)).read_text().splitlines()
            outcomes = [
                match[1] for match in (re.fullmatch(r"PASS (\w+): (.+)", line) for line in lines[:-1])
                if match
            ]
            if not lines or lines[-1] != "T59_PROTOCOL PASS (0 failures)" or len(outcomes) != len(checks):
                raise ValueError("no complete passing protocol result")
            if set(outcomes) != checks or len(lines) != len(checks) + 1:
                raise ValueError("protocol checks are missing, repeated or unknown")
            if codes.get(mode) != 0:
                raise ValueError("missing or nonzero exit code %s" % codes.get(mode))
        except (OSError, ValueError) as error:
            err.append("%s: %s" % (label, error))
        else:
            rep.append("%s rc=0 passed %d / %d" % (label, len(checks), len(checks)))
    return rep, err


if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[2:] not in ([], ["--archived"]):
        sys.exit(__doc__)
    archived = "--archived" in sys.argv[2:]
    rep, err = judge(sys.argv[1], archived)
    print("\n".join(rep + ["ERROR " + e for e in err]))
    print("T59_VERDICT %s (%d cells, %d errors)" % ("FAIL" if err else "PASS", len(rep), len(err)))
    if archived:
        sys.exit(1 if err else 0)
    protocol_rep, protocol_err = judge_protocol(Path(sys.argv[1]))
    print("\n".join(protocol_rep + ["ERROR " + e for e in protocol_err]))
    print("T59_PROTOCOL_VERDICT %s (%d/2 cells passed, %d errors)" %
          ("FAIL" if protocol_err else "PASS", len(protocol_rep), len(protocol_err)))
    sys.exit(1 if err or protocol_err else 0)

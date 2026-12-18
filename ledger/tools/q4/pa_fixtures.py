"""pi acceptance fixtures (v3.0.453): public CPython 3.11 stdlib sources (PSF licence) copied into pi work dirs, plus the lab pi
agent dir. Tier A (~32K): textwrap, shlex, fnmatch, csv with test_small.py and check_symbols.py; tier B (128-200K): the email
and http packages with check_b.py (v3.0.453 r1 had only http/client.py and cookies.py and peaked at 124K tokens). Each check must pass on the pristine copies.
usage: python3 -IB pa_fixtures.py <work root> <lab port>"""
import json, os, shutil, subprocess, sys

ROOT, PORT = sys.argv[1], int(sys.argv[2])
STD = "/usr/lib/python3.11"
TEST_SMALL = r'''import csv, fnmatch, io, os, shlex, textwrap
for m in (csv, fnmatch, shlex, textwrap):
    assert os.path.dirname(os.path.abspath(m.__file__)) == os.getcwd(), m.__file__
assert textwrap.wrap("The quick brown fox jumps over the lazy dog", 10) == ["The quick", "brown fox", "jumps over", "the lazy", "dog"]
assert textwrap.dedent("  a\n  b\n") == "a\nb\n"
assert textwrap.indent("a\nb\n", "> ") == "> a\n> b\n"
assert textwrap.shorten("Hello  world!", width=12) == "Hello world!"
assert textwrap.fill("aaa bbb ccc", width=7) == "aaa bbb\nccc"
assert shlex.split("a 'b c' d") == ["a", "b c", "d"]
assert shlex.quote("a b") == "'a b'" and shlex.join(["a", "b c"]) == "a 'b c'"
assert fnmatch.fnmatch("foo.py", "*.py") and not fnmatch.fnmatchcase("foo.PY", "*.py")
assert fnmatch.filter(["a.py", "b.txt"], "*.py") == ["a.py"]
assert fnmatch.translate("*.py") == "(?s:.*\\.py)\\Z"
assert fnmatch.translate("[!a-c]x") == "(?s:[^a-c]x)\\Z"
assert fnmatch.fnmatch("b1", "[a-c][0-9]") and not fnmatch.fnmatch("d1", "[a-c][0-9]")
assert list(csv.reader(io.StringIO('a,b\n"c,d",e\n'))) == [["a", "b"], ["c,d", "e"]]
print("ok")
'''
CHECK_SYMBOLS = r'''import ast, json
want = set()
for f in ("shlex.py", "fnmatch.py"):
    for n in ast.parse(open(f).read()).body:
        if isinstance(n, (ast.FunctionDef, ast.ClassDef)):
            want.add((f, n.name, "class" if isinstance(n, ast.ClassDef) else "function", n.lineno))
got = json.load(open("symbols.json"))
assert isinstance(got, list) and all(isinstance(o, dict) and set(o) >= {"file", "name", "kind", "line"} for o in got), "shape"
have = {(o["file"].split("/")[-1], o["name"], o["kind"], int(o["line"])) for o in got}
missing, extra = want - have, have - want
assert not missing and not extra, ("missing", sorted(missing), "extra", sorted(extra))
print("ok", len(have))
'''
CHECK_B = r'''import os, email, email.quoprimime as q, email.utils as u
from email import policy
from email.parser import BytesParser
assert os.path.dirname(os.path.dirname(os.path.abspath(email.__file__))) == os.getcwd(), email.__file__
assert q.body_encode("hello world") == "hello world"
assert q.header_encode(b"hello") == "=?iso-8859-1?q?hello?="
assert q.header_decode("a_b=3D") == "a b="
assert u.parseaddr("A <a@b.c>") == ("A", "a@b.c")
m = BytesParser(policy=policy.default).parsebytes(b"From: a@b.c\r\nSubject: hi\r\nContent-Type: text/plain\r\n\r\nbody\r\n")
assert m["subject"] == "hi" and m.get_content().strip() == "body"
print("ok")
'''

def copy(dst, files):
    os.makedirs(dst, exist_ok=True)
    n = 0
    for f in files:
        d = os.path.join(dst, f)
        os.makedirs(os.path.dirname(d), exist_ok=True)
        shutil.copyfile(os.path.join(STD, f), d)
        n += os.path.getsize(d)
    return n

def check(d, script):
    r = subprocess.run([sys.executable, "-B", script], cwd=d, capture_output=True, text=True)
    assert r.returncode == 0 and r.stdout.startswith("ok"), (d, script, r.stdout, r.stderr)

if os.path.exists(ROOT):
    sys.exit("work root exists: " + ROOT)
small = ["textwrap.py", "shlex.py", "fnmatch.py", "csv.py"]
for a in ("a_high", "a_xhigh"):
    d = os.path.join(ROOT, a)
    n = copy(d, small)
    open(os.path.join(d, "test_small.py"), "w").write(TEST_SMALL)
    open(os.path.join(d, "check_symbols.py"), "w").write(CHECK_SYMBOLS)
    check(d, "test_small.py")
    print(a, "source bytes", n)
big = sorted(os.path.relpath(os.path.join(r, f), STD) for r, _, fs in os.walk(STD + "/email") for f in fs if f.endswith(".py"))
big += sorted(os.path.relpath(os.path.join(r, f), STD) for r, _, fs in os.walk(STD + "/http") for f in fs if f.endswith(".py"))
d = os.path.join(ROOT, "b")
n = copy(d, big)
open(os.path.join(d, "check_b.py"), "w").write(CHECK_B)
check(d, "check_b.py")
print("b", len(big), "files, source bytes", n)

H = os.path.expanduser("~/pi")
A = H + "/agent-pa"
if not os.path.exists(A):
    src = H + "/agent-dir"
    os.makedirs(A)
    shutil.copytree(src + "/extensions", A + "/extensions")
    shutil.copytree(src + "/agents", A + "/agents")
    model = json.load(open(src + "/models.json"))["providers"]["qwen4-4090"]["models"][0]
    json.dump({"providers": {"qwen4-lab": {"baseUrl": "http://127.0.0.1:%d/v1" % PORT, "api": "openai-completions", "apiKey": "lab-no-auth",
               "compat": {"supportsStore": False}, "models": [model]}}}, open(A + "/models.json", "w"), indent=2)
    json.dump({"defaultProvider": "qwen4-lab", "defaultModel": model["id"], "defaultThinkingLevel": "high"}, open(A + "/settings.json", "w"), indent=2)
    w = H + "/bin/pi-pa"
    open(w, "w").write('#!/bin/sh\n# pi 1.10.0 against the lab server (pi acceptance, v3.0.453): its own agent dir, not the prod one\n'
                       'export PATH="$HOME/pi/node/bin:$PATH" PI_CODING_AGENT_DIR="$HOME/pi/agent-pa" PI_OFFLINE=1\n'
                       'exec "$HOME/pi/agent-pkg/node_modules/.bin/pi" "$@"\n')
    os.chmod(w, 0o755)
m = json.load(open(A + "/models.json"))["providers"]["qwen4-lab"]
print("pi-pa", m["baseUrl"], m["models"][0]["id"], m["models"][0]["contextWindow"], m["models"][0]["maxTokens"], json.dumps(m["models"][0].get("thinkingLevelMap")))

#!/usr/bin/env python3
"""Task bench: the two long-reading tasks of tier C, from the standard library of the machine. usage: tb_long.py <out dir>
The model reads a whole package (http about 60K tokens, email about 100K) and reports facts that a checker computes with ast."""
import ast, json, os, shutil, sys

LIB = os.path.dirname(os.__file__)
CHECK = '''import json, sys
want = json.load(open("/hidden/want.json"))
try:
    got = json.load(open("/app/answer.json"))
except Exception as e:
    print("no answer", e); sys.exit(1)
bad = 0
for f, w in want.items():
    g = got.get(f) if isinstance(got.get(f), dict) else {}
    for k in ("classes", "raises"):
        a = sorted(set(str(x) for x in g.get(k) or []))
        extra = set(a) - set(w[k]) - set(w.get("either", []))
        if extra or set(w[k]) - set(a):
            bad += 1; print(f, k, "missing", sorted(set(w[k]) - set(a)), "extra", sorted(extra))
sys.exit(1 if bad else 0)
'''


def facts(p):
    t = ast.parse(open(p, encoding="utf-8").read())
    r = set()
    for n in ast.walk(t):
        if isinstance(n, ast.Raise) and n.exc is not None:
            e = n.exc.func if isinstance(n.exc, ast.Call) else n.exc
            r.add(e.attr if isinstance(e, ast.Attribute) else getattr(e, "id", None))
    r = sorted(x for x in r if x and x.lstrip("_")[:1].isupper())
    top = sorted(n.name for n in t.body if isinstance(n, ast.ClassDef))
    # a class inside a module-level if or try may be named or left out
    either = sorted(n.name for b in t.body if isinstance(b, (ast.If, ast.Try)) for n in ast.walk(b) if isinstance(n, ast.ClassDef))
    return {"classes": top, "raises": r, "either": either}


for pk in ("http", "email"):
    d = os.path.join(sys.argv[1], "c-read-" + pk)
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d + "/hidden")
    os.makedirs(d + "/solution")
    shutil.copytree(os.path.join(LIB, pk), d + "/repo/" + pk, ignore=shutil.ignore_patterns("__pycache__", "*.rst", "mime"))
    fs = sorted(f for f in os.listdir(d + "/repo/" + pk) if f.endswith(".py"))
    want = {f: facts(os.path.join(d, "repo", pk, f)) for f in fs}
    json.dump(want, open(d + "/hidden/want.json", "w"), indent=1)
    open(d + "/hidden/check.py", "w").write(CHECK)
    json.dump(want, open(d + "/solution/answer.json", "w"), indent=1)
    open(d + "/solution/solve.sh", "w").write("cp /solution/answer.json /app/answer.json\n")
    json.dump({"grade": "script", "tier": "C", "source": "own", "limit_s": 1800}, open(d + "/task.json", "w"))
    open(d + "/prompt.md", "w").write(
        "I need to know the package %s/ well before I change it. Read every .py file directly in %s/ completely with the read tool, from the first line to the last, not only the parts a search finds.\n\n"
        "Then write answer.json in the working folder: one object with one entry for each of these files, keyed by its file name (for example \"%s\"). Each entry has two lists:\n"
        "- \"classes\": the names of the classes defined at the top level of the file;\n"
        "- \"raises\": the names of the exception classes that the code of the file raises by name with a raise statement (only the class name, without a module prefix; leave out a bare raise and a raise of a variable whose name starts with a lowercase letter).\n"
        "Use an empty list where there is none, and name each class once. Do not change any file of the package.\n\nWhen the file is written, tell me in at most ten sentences how the modules work together.\n" % (pk, pk, fs[-1]))
    print(pk, len(fs), "files", {k: sum(len(w[k]) for w in want.values()) for k in ("classes", "raises")})

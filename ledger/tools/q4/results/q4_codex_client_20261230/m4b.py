#!/usr/bin/env python3
"""rules_m4.txt. usage: m4.py run <out dir> <gateway port> | m4.py sum <out dir> <capture dir>"""
import ast, collections, glob, json, os, re, shutil, subprocess, sys, time
LAB = os.path.expanduser("~/inkling-lab-v3")
CX = LAB + "/tools-ext/codex-0.178.0-alpha.5"
STD = "/usr/lib/python3.11"
T1 = """This directory holds copies of the Python packages email and http, and check_b.py. You lead a small team. Start exactly two subagents with spawn_agent, both now, and go on with your own part while they work.
Subagent 1: in email/quoprimime.py add type hints to every public function (all parameters and the return value) without changing behaviour, then run "python3 -B check_b.py" and make sure it prints ok.
Subagent 2: read http/cookies.py completely, then write test_cookies.py in this directory: a unittest file with at least 8 test methods for SimpleCookie and Morsel, and run "python3 -B -m unittest test_cookies" until all tests pass.
Your own part: read email/message.py, email/header.py and email/_header_value_parser.py completely, then write classes.json: a JSON list with one object for each top-level class of these three files, with the keys file (the path as written here), name and line (the line number of the class statement).
When both subagents are done, run both checks yourself. Answer with exactly ALL DONE if everything passes, or else say what is wrong."""
T2 = """Next round, again as the lead: start exactly two new subagents with spawn_agent, both now (do not reuse the earlier ones), and go on with your own part while they work.
Subagent 1: write tools/count_defs.py. "python3 -B tools/count_defs.py DIR" prints one JSON object that maps the path of every .py file under DIR, relative to DIR, to the number of function definitions in it (def and async def, with methods and nested functions). Try it on email and on http.
Subagent 2: read http/client.py completely, then write raises.json: a JSON list with the numbers of the lines of http/client.py whose code raises IncompleteRead (not comments).
Your own part: read email/utils.py completely, add at its end a function is_ascii_header(value: str) -> bool that is True only if every character of value is printable ASCII (codes 32 to 126; an empty string gives True), and write test_ascii.py, a unittest file with at least 4 test methods for it; run it, and run check_b.py again.
When both subagents are done, look at their results yourself. Answer with exactly ALL DONE if everything is right, or else say what is wrong."""


def fixture(d):
    os.makedirs(d)
    for p in ("email", "http"):
        shutil.copytree(STD + "/" + p, d + "/" + p, ignore=lambda r, fs: [f for f in fs if not f.endswith(".py") and not os.path.isdir(r + "/" + f) or f == "__pycache__"])
    src = open(LAB + "/scratch/pa_fixtures.py").read()
    open(d + "/check_b.py", "w").write(re.search(r"CHECK_B = r'''(.*?)'''", src, re.S)[1])


def sh(d, *a):
    try:
        return subprocess.run(["timeout", "120", *a], cwd=d, capture_output=True, text=True)
    except OSError as e:
        return subprocess.CompletedProcess(a, 99, "", str(e))


def tests(d, name):
    r = sh(d, "python3", "-B", "-m", "unittest", name)
    m = re.search(r"Ran (\d+) test", r.stderr)
    return r.returncode == 0, int(m[1]) if m else 0


def check1(d):
    o = {}
    fs = {n.name: n for n in ast.parse(open(d + "/email/quoprimime.py").read()).body if isinstance(n, ast.FunctionDef) and n.name[0] != "_"}
    ref = {n.name for n in ast.parse(open(STD + "/email/quoprimime.py").read()).body if isinstance(n, ast.FunctionDef) and n.name[0] != "_"}
    o["hints"] = set(fs) >= ref and all(n.returns is not None and all(a.annotation is not None for a in n.args.args + n.args.kwonlyargs) for n in fs.values())
    o["check_b"] = sh(d, "python3", "-B", "check_b.py").stdout.startswith("ok")
    ok, n = tests(d, "test_cookies")
    o["test_cookies"] = ok and n >= 8
    want = {(f, n.name, n.lineno) for f in ("email/message.py", "email/header.py", "email/_header_value_parser.py") for n in ast.parse(open(STD + "/" + f).read()).body if isinstance(n, ast.ClassDef)}
    try:
        o["classes"] = {(x["file"], x["name"], int(x["line"])) for x in json.load(open(d + "/classes.json"))} == want
    except (OSError, ValueError, KeyError, TypeError):
        o["classes"] = False
    return o


def check2(d):
    o = {}
    for p in ("email", "http"):
        want = {}
        for r, _, fs in os.walk(d + "/" + p):
            for f in fs:
                if f.endswith(".py"):
                    want[os.path.relpath(r + "/" + f, d + "/" + p)] = sum(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) for n in ast.walk(ast.parse(open(r + "/" + f).read())))
        try:
            o["count_" + p] = json.loads(sh(d, "python3", "-B", "tools/count_defs.py", p).stdout) == want
        except ValueError:
            o["count_" + p] = False
    want = {n.lineno for n in ast.walk(ast.parse(open(d + "/http/client.py").read())) if isinstance(n, ast.Raise) and "IncompleteRead" in ast.dump(n)}
    try:
        o["raises"] = set(json.load(open(d + "/raises.json"))) == want
    except (OSError, ValueError, TypeError):
        o["raises"] = False
    r = sh(d, "python3", "-B", "-c", "from email.utils import is_ascii_header as f; print([f(x) for x in ('', 'a b~', 'a\\tb', '\\x7f', '\\xe9', '\\n')])")
    o["is_ascii"] = r.stdout.strip() == "[True, True, False, False, False, False]"
    ok, n = tests(d, "test_ascii")
    o["test_ascii"] = ok and n >= 4
    o["check_b"] = sh(d, "python3", "-B", "check_b.py").stdout.startswith("ok")
    return o


def run(out, port):
    h = out + "/codex_home"
    os.makedirs(h)
    open(h + "/config.toml", "w").write('''model = "openclaw/Qwen4-35B-A3B"
model_provider = "q4lab"
model_reasoning_effort = "high"
web_search = "disabled"
sandbox_mode = "workspace-write"
approval_policy = "never"

[model_providers.q4lab]
name = "Qwen4 lab"
base_url = "http://127.0.0.1:%d/v1"
wire_api = "responses"
model_catalog_url = "http://127.0.0.1:%d/v1/codex/models"
stream_idle_timeout_ms = 300000
request_max_retries = 0
stream_max_retries = 0
''' % (port, port))
    env = dict(os.environ, CODEX_HOME=h, PATH=CX + "/path:" + os.environ["PATH"])
    exe = CX + "/bin/codex-x86_64-unknown-linux-musl"
    f = open(out + "/turns.jsonl", "w")
    for k in (1, 2, 3, 4, 5, 6):
        d = "%s/w%d" % (out, k)
        fixture(d)
        tid = None
        for t, text, chk in ((1, T1, check1), (2, T2, check2)):
            n = "%s/s%d_t%d" % (out, k, t)
            a = [exe, "exec"] + (["resume"] if t == 2 else []) + ["--json", "--skip-git-repo-check", "-o", n + ".txt"] + ([tid] if t == 2 else []) + [text]
            t0 = time.time()
            with open(n + ".jsonl", "w") as o, open(n + ".err", "w") as e:
                try:
                    rc = subprocess.run(a, cwd=d, env=env, stdin=subprocess.DEVNULL, stdout=o, stderr=e, timeout=2400).returncode
                except subprocess.TimeoutExpired:
                    rc = 124
            t1 = time.time()
            ev = [json.loads(l) for l in open(n + ".jsonl") if l.startswith("{")]
            tid = tid or next((x["thread_id"] for x in ev if x.get("type") == "thread.started"), None)
            last = open(n + ".txt").read().strip() if os.path.exists(n + ".txt") else ""
            c = chk(d)
            r = {"s": k, "t": t, "rc": rc, "t0": t0, "t1": t1, "thread": tid, "all_done": last == "ALL DONE", "last": last[:300], "checks": c,
                 "events": collections.Counter(x.get("type") for x in ev), "failed": [x for x in ev if x.get("type") in ("turn.failed", "error")][:3]}
            f.write(json.dumps(r) + "\n"); f.flush()
            print("s%d t%d rc %d %.0f s done %s checks %s" % (k, t, rc, t1 - t0, r["all_done"], c), flush=True)
            if not tid:
                break


J = {"string": str, "object": dict, "array": list, "boolean": bool, "null": type(None)}


def fits(v, s, at="$"):
    """What does not fit, or None. Types, required, unknown keys, enum, items, anyOf."""
    if not isinstance(s, dict):
        return None
    for alt in ("anyOf", "oneOf"):
        if alt in s:
            return None if any(fits(v, x, at) is None for x in s[alt]) else at + ": no " + alt
    ty = s.get("type")
    if ty:
        def is_(t):
            if t == "number":
                return isinstance(v, (int, float)) and not isinstance(v, bool)
            if t == "integer":
                return isinstance(v, (int, float)) and not isinstance(v, bool) and v == int(v)
            return isinstance(v, J[t])
        if not any(is_(t) for t in (ty if isinstance(ty, list) else [ty])):
            return "%s: %s is not %s" % (at, type(v).__name__, ty)
    if "enum" in s and v not in s["enum"]:
        return at + ": not in enum"
    if isinstance(v, dict):
        p = s.get("properties") or {}
        for k in s.get("required") or []:
            if k not in v:
                return "%s: no %s" % (at, k)
        for k, x in v.items():
            if k in p:
                e = fits(x, p[k], at + "." + k)
                if e:
                    return e
            elif s.get("additionalProperties") is False:
                return "%s: unknown %s" % (at, k)
    if isinstance(v, list):
        for i, x in enumerate(v):
            e = fits(x, s.get("items"), "%s[%d]" % (at, i))
            if e:
                return e
    return None


def sum_(out, cap):
    sys.path.insert(0, os.path.expanduser("~/qwen4-prod/gateway"))
    import capture_gw as cg
    b = cg.load_blobs(cap)
    turns = [json.loads(l) for l in open(out + "/turns.jsonl")]
    recs = [r for r in cg.records(cap) if r["path"].endswith("/responses") and any(t["t0"] <= r["ts"] <= t["t1"] for t in turns)]
    first = lambda r: min((r["times"][k] for k in ("first_reasoning", "first_text", "first_tool") if k in r["times"]), default=r["times"]["end"])
    subs = []
    for f in glob.glob(out + "/codex_home/sessions/**/rollout-*.jsonl", recursive=True):
        m = json.loads(open(f).readline())["payload"]
        x = os.path.basename(f)[8:27]
        if isinstance(m.get("source"), dict):
            subs.append((m["id"], m.get("source"), time.mktime(time.strptime(x, "%Y-%m-%dT%H-%M-%S"))))
    calls, bad, seen, kinds = 0, [], set(), collections.Counter()
    errs = collections.Counter()
    for r in recs:
        q = cg.restore(r, b)
        tools = {}
        for t in q.get("tools") or []:
            if t.get("type") == "function":
                tools[t["name"]] = t.get("parameters")
            elif t.get("type") == "namespace":
                for u in t.get("tools") or []:
                    tools[u["name"]] = tools[(t.get("name") or "") + "." + u["name"]] = u.get("parameters")
            else:
                tools[t.get("name") or t.get("type")] = None
        for x in q.get("input") or []:
            if x.get("type") in ("function_call_output", "custom_tool_call_output") and x.get("call_id") not in seen:
                s = x.get("output") if isinstance(x.get("output"), str) else json.dumps(x.get("output"))
                seen.add(x.get("call_id"))
                for w in ("failed to parse", "unsupported call", "invalid arguments", "missing field", "unknown field", "invalid type"):
                    if s[:400].lower().find(w) >= 0:
                        errs[w] += 1
        rep = r.get("reply") or {}
        rep = rep.get("response") if isinstance(rep.get("response"), dict) else rep
        for x in rep.get("output") or []:
            if x.get("type") not in ("function_call", "custom_tool_call"):
                continue
            calls += 1
            kinds[x.get("name")] += 1
            if x.get("name") not in tools:
                bad.append(("name", x.get("name")))
            elif x["type"] == "function_call":
                try:
                    e = fits(json.loads(x["arguments"]), tools[x["name"]])
                except ValueError:
                    e = "not JSON"
                if e:
                    bad.append((x["name"], e))
    st = collections.Counter((r["status"], (r.get("reply") or {}).get("status") if isinstance(r.get("reply"), dict) else None, isinstance(r.get("reply"), dict) and r["reply"].get("complete"), bool(r.get("client_left"))) for r in recs)
    print("requests %d, (status, reply status, complete, client left): %s" % (len(recs), dict(st)))
    print("tool calls %d %s; not fitting %d %s; tool outputs that speak of arguments: %s" % (calls, dict(kinds), len(bad), bad[:8], dict(errs)))
    use = [(r["reply"].get("usage") or {}) for r in recs if isinstance(r.get("reply"), dict)]
    pt = sorted(u.get("input_tokens") or 0 for u in use)
    print("reply keys", sorted((recs[0].get("reply") or {}).keys())[:20], "times", recs[0]["times"])
    if pt:
        print("prompt tokens median %d, P90 %d, max %d; cached %.3f" % (pt[len(pt) // 2], pt[int(.9 * len(pt))], pt[-1], sum((u.get("input_tokens_details") or {}).get("cached_tokens") or 0 for u in use) / max(1, sum(pt))))
    good = 0
    for t in turns:
        w = [r for r in recs if t["t0"] <= r["ts"] <= t["t1"]]
        e = sorted([(r["ts"], 1) for r in w] + [(r["ts"] + r["times"]["end"], -1) for r in w])
        n = top = 0
        for _, x in e:
            n += x; top = max(top, n)
        new = [s for s in subs if s[0] != t["thread"] and t["t0"] - 1 <= s[2] <= t["t1"]]
        ok = t["rc"] == 0 and t["all_done"] and all(t["checks"].values()) and not t["failed"]
        good += ok
        fb = sorted(map(first, w)) or [0]
        print("s%d t%d %s: %.0f s, %d requests, %d subagents, most in flight %d; first token median %.2f P90 %.2f max %.2f s; missed %s" % (
            t["s"], t["t"], "PASS" if ok else "MISS", t["t1"] - t["t0"], len(w), len(new), top, fb[len(fb) // 2], fb[int(.9 * len(fb))], fb[-1], [k for k, v in t["checks"].items() if not v] + ([] if t["all_done"] else ["answer: " + t["last"][:160]])))
    print("turns that pass %d of %d" % (good, len(turns)))


if sys.argv[1] == "run":
    run(os.path.abspath(sys.argv[2]), int(sys.argv[3]))
else:
    sum_(sys.argv[2], sys.argv[3])

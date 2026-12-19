#!/usr/bin/env python3
"""v3.0.483 G3: finds commits of codex-java-lsp-mcp whose own tests fail before and pass after on this host. usage: harvest_ts.py <checkout with node_modules> <work dir> [jobs]"""
import concurrent.futures as cf, json, os, shutil, subprocess, sys
R, W, N = sys.argv[1], sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 8
ENV = dict(os.environ, PATH=os.path.expanduser("~/pi/node/bin") + ":" + os.environ["PATH"], JAVA_LSP_ISOLATED_VALIDATION="1")
def sh(*a, cwd=R, t=200, env=ENV):
    try: r = subprocess.run(a, cwd=cwd, env=env, capture_output=True, text=True, errors="replace", timeout=t); return r.returncode, r.stdout + r.stderr
    except subprocess.TimeoutExpired: return 124, ""
def candidates():
    for l in sh("git", "log", "--no-merges", "--format=%H", "-n", "700")[1].split():
        st = [x.split("\t") for x in sh("git", "show", "--numstat", "--format=", l)[1].strip().splitlines()]
        src = [x for x in st if x[2].startswith("src/") and x[2].endswith(".ts") and not x[2].endswith(".test.ts")]; tst = [x[2] for x in st if x[2].startswith("src/") and x[2].endswith(".test.ts")]
        n = sum(int(x[0]) + int(x[1]) for x in src if x[0] != "-")
        if src and tst and len(src) <= 8 and 8 <= n <= 450: yield l, [x[2] for x in src], tst, n
def tree(c, d):
    shutil.rmtree(d, ignore_errors=True); os.makedirs(d); subprocess.run("git archive %s | tar x -C %s" % (c, d), shell=True, cwd=R, check=True); os.symlink(R + "/node_modules", d + "/node_modules")
def run(d, tests):
    sh("npx", "tsc", "-p", "tsconfig.json", "--noCheck", cwd=d); out = {}
    for t in tests:
        h = d + "/.h"; os.makedirs(h, exist_ok=True); rc, o = sh("node", "--test", "--test-reporter=tap", "dist/" + t[4:-3] + ".js", cwd=d, t=90, env=dict(ENV, HOME=h, TMPDIR=h)); g = lambda k: next((int(x.split()[2]) for x in o.splitlines() if x.startswith("# " + k + " ")), -1)
        out[t] = [rc, g("pass"), g("fail")]
    return out
def one(c):
    h, src, tst, n = c; d = W + "/" + h[:8]
    try:
        tree(h, d + "/new"); new = run(d + "/new", tst)
        if any(v[0] for v in new.values()): return None
        tree(h + "^", d + "/old")
        for t in tst: os.makedirs(os.path.dirname(d + "/old/" + t), exist_ok=True); shutil.copy(d + "/new/" + t, d + "/old/" + t) if os.path.exists(d + "/new/" + t) else None
        old = run(d + "/old", tst)
        if not any(v[0] for v in old.values()): return None
        return {"c": h[:8], "date": sh("git", "show", "-s", "--format=%cs", h)[1].strip(), "subj": sh("git", "show", "-s", "--format=%s", h)[1].strip(), "src": src, "lines": n, "old": old, "new": new}
    except Exception as e: return {"c": h[:8], "err": repr(e)[:200]}
    finally: subprocess.run(["chmod", "-R", "u+w", d]); shutil.rmtree(d, ignore_errors=True)
os.makedirs(W, exist_ok=True); cs = list(candidates()); print("candidates", len(cs), flush=True)
with cf.ThreadPoolExecutor(N) as ex, open(W + "/harvest.jsonl", "w") as f:
    for r in ex.map(one, cs):
        if r: f.write(json.dumps(r) + "\n"); f.flush()
print("HARVEST_DONE", flush=True)

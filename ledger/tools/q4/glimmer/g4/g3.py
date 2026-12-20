#!/usr/bin/env python3
"""v3.0.483 G3: runs and grades the paired coding tasks in containers without network.
  g3.py validate <task dir> [repeat]                     the start must fail the hidden tests and the reference solution must pass them
  g3.py index                                            writes index.json, the list of tasks
  g3.py run <arm> <task dir> <rep> <thinking> <out dir>  one attempt: pi in a container; one JSON line in <out>/runs.jsonl, the work tree is kept
  g3.py grade <out>/<arm>/<task>.<thinking>.r<rep>       grades a kept work tree; one JSON line in <out>/grades.jsonl
"""
import json, os, re, shutil, subprocess, sys, time, uuid
H = os.path.expanduser("~"); G = H + "/glimmer"; IMG = "python:3.12-slim"
MVN = "mvn -o -q -B -pl spring-boot-payment "
def box(work, cmd, timeout, sock=None, home=None, env=()):
    """Runs cmd in work, with the host's /usr read-only, 8 CPUs, 10 GB and no network; returns (rc or None on timeout, seconds)."""
    name = "g3-" + uuid.uuid4().hex[:10]; home = home or work + "/../home"; os.makedirs(home, exist_ok=True); home = os.path.realpath(home)
    a = ["docker", "run", "--rm", "--name", name, "--network", "none", "--user", "%d:%d" % (os.getuid(), os.getgid()), "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--memory", "10g", "--memory-swap", "10g", "--cpus", "8", "--pids-limit", "2048",
         "--tmpfs", "/tmp:exec,size=4g", "-v", "/usr:/usr:ro", "-v", "/etc/alternatives:/etc/alternatives:ro", "-v", "/etc/java-17-openjdk:/etc/java-17-openjdk:ro", "-v", G + "/tools:/opt/tools:ro", "-v", G + "/m2:/opt/m2:ro", "-v", H + "/pi/node-v22.24.0-linux-x64:/opt/node:ro", "-v", H + "/pi/agent-pkg:/opt/pi:ro", "-v", G + "/g3/bin:/opt/g3:ro",
         "-v", os.path.realpath(work) + ":/work", "-v", home + ":/sandbox", "-w", "/work"]
    if sock: a += ["-v", sock + ":/run/model"]
    if os.path.exists(work + "/package.json"): os.makedirs(work + "/node_modules", exist_ok=True); a += ["-v", G + "/work/jl/node_modules:/work/node_modules:ro"]
    e = {"HOME": "/sandbox", "JAVA_HOME": "/opt/tools/jdk21", "PATH": "/opt/tools/maven/bin:/opt/tools/jdk21/bin:/opt/node/bin:/usr/local/bin:/usr/bin:/bin", "MAVEN_OPTS": "-Xmx1g -Dmaven.repo.local=/sandbox/m2 -Dmaven.repo.local.tail=/opt/m2", "JAVA_LSP_ISOLATED_VALIDATION": "1", "LANG": "C.UTF-8", "TZ": "Asia/Shanghai", "GIT_PAGER": "cat", "PAGER": "cat", **dict(env)}
    for k, v in e.items(): a += ["-e", k + "=" + v]
    t = time.time(); log = open(home + "/../" + "box.txt", "ab")
    p = subprocess.Popen(a + [IMG, "bash", "-c", cmd], stdout=log, stderr=log, stdin=subprocess.DEVNULL)
    try: rc = p.wait(timeout)
    except subprocess.TimeoutExpired: subprocess.run(["docker", "kill", name], capture_output=True); p.wait(); rc = None
    log.close(); return rc, time.time() - t
def mysql(t, g):
    """Runs V1, the dirty data and the submitted V2 on a real MySQL 8.4 without network. Returns (ok, reason)."""
    n = "g3-mysql-" + uuid.uuid4().hex[:8]; m = g + "/spring-boot-payment/src/main/resources/db/migration/"; rd = lambda p: open(p, "rb").read()
    subprocess.run(["docker", "run", "-d", "--rm", "--name", n, "--network", "none", "--memory", "2g", "--cpus", "4", "--tmpfs", "/var/lib/mysql:size=1g", "-e", "MYSQL_ALLOW_EMPTY_PASSWORD=1", "-e", "MYSQL_DATABASE=pay", "mysql:8.4"], check=True, capture_output=True)
    sql = lambda b: subprocess.run(["docker", "exec", "-i", n, "mysql", "-h127.0.0.1", "-uroot", "-N", "--default-character-set=utf8mb4", "pay"], input=b, capture_output=True, timeout=120)
    try:
        for _ in range(240):
            if sql(b"SELECT 1").returncode == 0: break
            time.sleep(0.5)
        else: raise RuntimeError("mysql did not start")
        for b in (rd(t + "/mysql/../repo/spring-boot-payment/src/main/resources/db/migration/V1__legacy.sql"), rd(t + "/mysql/data.sql")):
            p = sql(b); assert p.returncode == 0, p.stderr
        p = sql(rd(m + "V2__split_buyer_and_cents.sql"))
        if p.returncode: return False, "V2: " + p.stderr.decode()[-300:]
        p = sql(rd(t + "/mysql/check.sql")); got = p.stdout.decode()
        if p.returncode or got != open(t + "/mysql/expected.txt").read(): return False, "data: " + (p.stderr.decode() + got)[:900]
        p = sql(b"INSERT INTO t_payment (id, order_no, channel, channel_trade_no, status, amount_cents, created_at) VALUES (99, 'O1', 'ALIPAY', 'A1', 'SUCCESS', 1, NOW())")
        return b"ERROR 1062" in p.stderr, "unique key"
    finally: subprocess.run(["docker", "kill", n], capture_output=True)
def rmtree(d): subprocess.run(["chmod", "-R", "u+w", d], capture_output=True); shutil.rmtree(d, ignore_errors=True)
def surefire(work, pat="Hidden"):
    n = {"tests": 0, "bad": 0, "failed": []}; d = work + "/spring-boot-payment/target/surefire-reports"
    for f in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        if f.startswith("TEST-") and pat in f:
            s = open(d + "/" + f).read(); 
            for c in re.findall(r"<testcase .*?(?:/>|</testcase>)", s, re.S):
                n["tests"] += 1
                if "<failure" in c or "<error" in c: n["bad"] += 1; n["failed"].append(re.search(r'name="([^"]*)"', c)[1])
    return n
def types(g, home):
    box(g, "npx tsc -p tsconfig.json --noEmit --pretty false > .types.txt", 300, home=home); s = open(g + "/.types.txt").read(); os.remove(g + "/.types.txt")
    return {re.sub(r"\(\d+,\d+\)", "", x) for x in s.splitlines() if re.match(r"\S+\(\d+,\d+\): error", x)}
def grade(t, work):
    """Copies the hidden files into a copy of work and runs them there. Returns {ok, ...}."""
    d = json.load(open(t + "/task.json")); g = work.rstrip("/") + ".grade"; rmtree(g); subprocess.run(["cp", "-a", "--reflink=auto", work, g], check=True); home = g + ".home"; rmtree(home); r = {}
    if d["grade"] == "answer":
        try: a = json.load(open(g + "/answer.json"))
        except (OSError, ValueError): a = {}
        norm = lambda s: re.sub(r"\.ts(?=#)", "", str(s).strip().split("(")[0].replace("::", "#")).split("/")[-1]; ans = lambda s: norm(s) if d["repo"] == "ts" else norm(s).split(".")[-1]
        hit = {k: isinstance(a.get(k), dict) and ans(a[k].get("method", "")) in (v if isinstance(v, list) else [v]) for k, v in d["answer"].items()}
        dirty = subprocess.run("git status --porcelain | grep -v answer.json", shell=True, cwd=g, capture_output=True, text=True).stdout if os.path.isdir(g + "/.git") else ""
        r = {"ok": all(hit.values()) and not dirty.strip(), "hit": hit, "changed_code": bool(dirty.strip())}
    elif d["grade"] == "maven":
        rmtree(g + "/spring-boot-payment/target"); shutil.copytree(t + "/hidden", g, dirs_exist_ok=True)
        # hidden tests alone: the agent's own tests are compiled with them but do not decide
        rc, s = box(g, MVN + "-Dtest='Hidden*' -Dsurefire.failIfNoSpecifiedTests=false -Dmaven.test.failure.ignore=true test", 900, home=home); n = surefire(g); r = {"ok": rc == 0 and n["tests"] >= d["tests"] and n["bad"] == 0 if d.get("tests") else rc == 0 and n["tests"] > 0 and n["bad"] == 0, "rc": rc, **n}
        if os.path.isdir(t + "/mysql") and r["ok"]: r["mysql"], why = mysql(t, g); r["ok"] = r["mysql"]; r["mysql_error"] = None if r["mysql"] else why
    elif d["grade"] == "mutants":
        rmtree(g + "/spring-boot-payment/target"); src = subprocess.run(["git", "status", "--porcelain", "--", "spring-boot-payment/src/main", "pom.xml"], cwd=g, capture_output=True, text=True).stdout if os.path.isdir(g + "/.git") else ""
        rc, s = box(g, MVN + "test", 600, home=home); n = surefire(g, ""); r = {"base_rc": rc, "tests": n["tests"], "failed": n["failed"], "changed_code": bool(src.strip()), "killed": []}
        if rc == 0 and not src.strip():
            for i, (p, a, b) in enumerate(d["mutants"]):
                s0 = open(g + "/" + p).read(); assert s0.count(a) == 1; open(g + "/" + p, "w").write(s0.replace(a, b)); rmtree(g + "/spring-boot-payment/target")
                rc, _ = box(g, MVN + "test", 600, home=home); r["killed"] += [i] if rc != 0 else []; open(g + "/" + p, "w").write(s0)
        r["ok"] = len(r["killed"]) >= d["need"]
    elif d["grade"] == "node":
        r = {"res": {}}; new = sorted(types(g, home) - set(json.load(open(t + "/types_base.json")))); r["new_type_errors"] = new[:10]  # the submitted tree on its own, against the start
        shutil.copytree(t + "/hidden", g, dirs_exist_ok=True); rmtree(g + "/dist"); box(g, "npx tsc -p tsconfig.json --noCheck", 300, home=home)
        left = [p for p, x in d.get("absent", []) if subprocess.run(["grep", "-rqE", x, g + "/" + p]).returncode == 0]; r["left"] = left
        for f in d["tests"]: rc, _ = box(g, "node --test dist/%s.js" % f[4:-3], 180, home=home); r["res"][f] = rc
        r["ok"] = not new and not left and all(v == 0 for v in r["res"].values())
    elif d["grade"] == "node-mutants":
        f = d["test_file"]; dirty = subprocess.run(["git", "status", "--porcelain"], cwd=g, capture_output=True, text=True).stdout.splitlines(); extra = [x for x in dirty if x[3:] != f]; js = "dist/" + f[4:-3] + ".js"
        go = lambda: box(g, "rm -rf dist; npx tsc -p tsconfig.json --noCheck; node --test --test-timeout=60000 " + js, 300, home=home)[0]
        base = [go() for _ in range(2)] if os.path.exists(g + "/" + f) else [1]; r = {"base_rc": base, "changed_code": bool(extra), "killed": []}
        if not any(base) and not extra:
            for i, (p, x, y) in enumerate(d["mutants"]):
                s0 = open(g + "/" + p).read(); assert s0.count(x) == 1, x; open(g + "/" + p, "w").write(s0.replace(x, y)); r["killed"] += [i] if go() != 0 else []; open(g + "/" + p, "w").write(s0)
        r["ok"] = len(r["killed"]) >= d["need"]
    shutil.copy(g + "/../box.txt", g + "/../grade.txt") if os.path.exists(g + "/../box.txt") else None
    rmtree(g); rmtree(home); return r
def start(t, w, which="repo"):
    rmtree(w); os.makedirs(os.path.dirname(w), exist_ok=True); shutil.copytree(t + "/" + which, w, symlinks=True)
    subprocess.run("git init -q && git add -A && git -c user.name=dev -c user.email=dev@localhost commit -qm base", shell=True, cwd=w, check=True)
def validate(t, n):
    out = {"id": os.path.basename(t)}; b = G + "/g3/val/" + out["id"]
    if json.load(open(t + "/task.json"))["grade"] == "node": start(t, b + "/types"); json.dump(sorted(types(b + "/types", b + "/types.home")), open(t + "/types_base.json", "w")); rmtree(b + "/types"); rmtree(b + "/types.home")
    for which, k in (("repo", 1), ("solution", n)):
        for i in range(k): start(t, b + "/" + which, "repo" if which == "repo" else "repo"); shutil.copytree(t + "/solution", b + "/" + which, dirs_exist_ok=True, symlinks=True) if which == "solution" else None; r = grade(t, b + "/" + which); out.setdefault(which, []).append(r)
    ok = not out["repo"][0]["ok"] and all(r["ok"] for r in out["solution"]); print(("VALID " if ok else "INVALID ") + json.dumps(out, ensure_ascii=False)[:1500], flush=True)
    rmtree(b) if ok else None
def run(arm, t, rep, think, out):
    i = os.path.basename(t); d = "%s/%s/%s.%s.r%s" % (out, arm, i, think, rep); rmtree(d); w = d + "/w"; start(t, w); home = d + "/home"; os.makedirs(home)
    shutil.copytree(H + "/pi/" + {"qwen": "agent-pa", "glimmer": "agent-gl"}[arm], home + "/agent"); sock = out + "/sock"; prompt = open(t + "/prompt.md").read(); open(home + "/prompt.md", "w").write(prompt)
    t0 = time.time(); rc, s = box(w, "python3 /opt/g3/relay.py tcp 18344 /run/model/s & sleep 0.5; PI_CODING_AGENT_DIR=/sandbox/agent PI_OFFLINE=1 /opt/pi/node_modules/.bin/pi -p -na --thinking %s --session-dir /sandbox/sessions \"$(cat /sandbox/prompt.md)\" > /sandbox/out.txt 2>&1" % think, 1800, sock=sock, home=home); t1 = time.time()
    diff = subprocess.run("git add -A && git diff --cached --stat HEAD | tail -1; git diff --cached HEAD > ../diff.patch", shell=True, cwd=w, capture_output=True, text=True).stdout.strip()
    with open(out + "/runs.jsonl", "a") as f: f.write(json.dumps({"arm": arm, "task": i, "rep": int(rep), "think": think, "t0": t0, "t1": t1, "wall": round(s, 1), "rc": rc, "timeout": rc is None, "diff": diff}, ensure_ascii=False) + "\n")
    shutil.copytree(home + "/sessions", d + "/sessions", dirs_exist_ok=True) if os.path.isdir(home + "/sessions") else None; shutil.copy(home + "/out.txt", d) if os.path.exists(home + "/out.txt") else None; rmtree(home)
def grade_run(d):
    """Grades one saved attempt <out>/<arm>/<task>.<think>.r<rep>; keeps the diff and the session, drops the work tree."""
    out, arm, name = d.rsplit("/", 2); i, think, rep = name.rsplit(".", 2); s = json.load(open(G + "/g3/index.json"))[i]
    if not os.path.isdir(d + "/w"): return
    try: g = grade(s, d + "/w")
    except Exception as e: g = {"ok": None, "grade_error": repr(e)[:300]}
    with open(out + "/grades.jsonl", "a") as f: f.write(json.dumps({"arm": arm, "task": i, "rep": int(rep[1:]), "think": think, **g}, ensure_ascii=False) + "\n")
    if g["ok"] is not None: rmtree(d + "/w")
if sys.argv[1] == "validate": validate(sys.argv[2].rstrip("/"), int(sys.argv[3]) if len(sys.argv) > 3 else 1)
elif sys.argv[1] == "mysql": print(mysql(sys.argv[2].rstrip("/"), sys.argv[3]))
elif sys.argv[1] == "run": run(*sys.argv[2:])
elif sys.argv[1] == "grade": grade_run(os.path.realpath(sys.argv[2]))
elif sys.argv[1] == "index": json.dump({os.path.basename(p): p for r in ("spring", "ts") for p in sorted(os.path.join(G, "g3", r, x) for x in os.listdir(G + "/g3/" + r))}, open(G + "/g3/index.json", "w"), indent=1)

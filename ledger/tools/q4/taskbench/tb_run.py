#!/usr/bin/env python3
"""Task bench: runs and grades tasks of all tiers in containers without network. Tier A here; the G3 coding tasks go through glimmer/g3/bin/g3.py.
  tb_run.py validate <task dir ...>                       the start must fail the hidden check, the reference must pass it three times
  tb_run.py run <arm> <task dir> <rep> <thinking> <out>   one attempt with pi, graded at once; appends to <out>/runs.jsonl and grades.jsonl
<out>/sock/s must be the relay to the model (block.sh)."""
import json, os, shutil, subprocess, sys, time, uuid

H = os.path.expanduser("~")
G = H + "/glimmer"


def box(app, cmd, timeout, home, mounts=(), log=None, task=None):
    """cmd in /app with the host's /usr read-only, 8 CPUs, 10 GB, no network; (rc or None on timeout, seconds)."""
    name = "tb-" + uuid.uuid4().hex[:10]
    os.makedirs(home, exist_ok=True)
    d = json.load(open(task + "/task.json")) if task else {}
    img = d.get("image")
    a = ["docker", "run", "--rm", "--name", name, "--network", "none", "--user", "%d:%d" % (os.getuid(), os.getgid()), "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
         "--memory", "10g", "--memory-swap", "10g", "--cpus", "8", "--pids-limit", "2048", "--tmpfs", "/tmp:exec,size=4g", *([] if img else ["-v", "/usr:/usr:ro", "-v", "/etc/alternatives:/etc/alternatives:ro"]),
         "-v", H + "/pi/node-v22.24.0-linux-x64:/opt/node:ro", "-v", H + "/pi/agent-pkg:/opt/pi:ro", "-v", G + "/g3/bin:/opt/g3:ro", "-v", os.path.realpath(app) + ":/app", "-v", os.path.realpath(home) + ":/sandbox", "-w", "/app"]
    for m in list(mounts) + [x.replace("~", H, 1) for x in d.get("mounts", [])]:
        a += ["-v", m]
    if d.get("npm"):
        a += ["-v", H + "/taskbench/npm.sock.d:/run/npm"]
        cmd = "python3 /opt/g3/relay.py tcp 4873 /run/npm/s & sleep 0.5; " + cmd
    for k, v in {"HOME": "/sandbox", "PATH": "/opt/node/bin:/usr/local/bin:/usr/bin:/bin", "LANG": "C.UTF-8", "TZ": "UTC", "GIT_PAGER": "cat", "PAGER": "cat", "PYTHONDONTWRITEBYTECODE": "1", **d.get("env", {})}.items():
        a += ["-e", k + "=" + v]
    t = time.time()
    with open(log or os.devnull, "ab") as f:
        p = subprocess.Popen(a + [img or "python:3.12-slim", "bash", "-c", cmd], stdout=f, stderr=f, stdin=subprocess.DEVNULL)
        try:
            rc = p.wait(timeout)
        except subprocess.TimeoutExpired:
            subprocess.run(["docker", "kill", name], capture_output=True)
            p.wait()
            rc = None
    return rc, time.time() - t


def rmtree(d):
    subprocess.run(["chmod", "-R", "u+w", d], capture_output=True)
    shutil.rmtree(d, ignore_errors=True)


def grade(t, w, log):
    """On a copy, so that the kept tree stays as the agent left it."""
    g = w + ".grade"
    rmtree(g)
    shutil.copytree(w, g, symlinks=True)
    rc, _ = box(g, "python3 /hidden/check.py", 900, g + ".home", [t + "/hidden:/hidden:ro"], log, t)
    rmtree(g)
    rmtree(g + ".home")
    return rc == 0


def validate(t):
    b = H + "/taskbench/val/" + os.path.basename(t)
    rmtree(b)
    os.makedirs(b)
    r = []
    for i in range(4):
        w = "%s/w%d" % (b, i)
        shutil.copytree(t + "/repo", w, symlinks=True)
        if i:
            rc, _ = box(w, "bash /solution/solve.sh", 900, b + "/home", [t + "/solution:/solution:ro"], b + "/solve.txt", t)
            if rc:
                r.append("solve rc %s" % rc)
                continue
        r.append(grade(t, w, b + "/grade.txt"))
    ok = r == [False, True, True, True]
    print("VALID  " if ok else "INVALID", os.path.basename(t), r, "" if ok else open(b + "/grade.txt").read()[-600:], flush=True)
    if ok:
        rmtree(b)
    return ok


def run(arm, t, rep, think, out):
    i = os.path.basename(t)
    limit = json.load(open(t + "/task.json"))["limit_s"]
    d = "%s/%s/%s.%s.r%s" % (out, arm, i, think, rep)
    rmtree(d)
    w, home = d + "/w", d + "/home"
    shutil.copytree(t + "/repo", w, symlinks=True)
    shutil.copytree(H + "/pi/agent-pa", home + "/agent", symlinks=True)
    shutil.copy(t + "/prompt.md", home + "/prompt.md")
    t0 = time.time()
    rc, s = box(w, "python3 /opt/g3/relay.py tcp 18344 /run/model/s & sleep 0.5; PI_CODING_AGENT_DIR=/sandbox/agent PI_OFFLINE=1 /opt/node/bin/node /opt/pi/node_modules/.bin/pi -p -na --thinking %s --session-dir /sandbox/sessions \"$(cat /sandbox/prompt.md)\" > /sandbox/out.txt 2>&1" % think,
                limit, home, [out + "/sock:/run/model"], None, t)
    t1 = time.time()
    ok = grade(t, w, d + "/grade.txt")
    key = {"arm": arm, "task": i, "rep": int(rep), "think": think}
    with open(out + "/runs.jsonl", "a") as f:
        f.write(json.dumps({**key, "t0": t0, "t1": t1, "wall": round(s, 1), "rc": rc, "timeout": rc is None}) + "\n")
    with open(out + "/grades.jsonl", "a") as f:
        f.write(json.dumps({**key, "ok": ok}) + "\n")
    if os.path.isdir(home + "/sessions"):
        shutil.copytree(home + "/sessions", d + "/sessions")
    if os.path.exists(home + "/out.txt"):
        shutil.copy(home + "/out.txt", d)
    rmtree(home)
    print(i, "r" + rep, "ok" if ok else "FAILED", round(s, 1), "rc", rc, flush=True)


if sys.argv[1] == "validate":
    bad = [t for t in sys.argv[2:] if not validate(os.path.realpath(t))]
    print(len(sys.argv) - 2 - len(bad), "valid,", len(bad), "not valid")
    sys.exit(bool(bad))
elif sys.argv[1] == "regrade":  # <run dir> <task ...>: after a repaired checker (same prompt), from the kept trees; the old grades stay in grades.jsonl.old
    out, ts = os.path.realpath(sys.argv[2]), sys.argv[3:]
    g = [json.loads(l) for l in open(out + "/grades.jsonl")]
    shutil.copy(out + "/grades.jsonl", out + "/grades.jsonl.old")
    for x in g:
        if x["task"] in ts:
            d = "%s/%s/%s.%s.r%s" % (out, x["arm"], x["task"], x["think"], x["rep"])
            was, x["ok"] = x["ok"], grade(H + "/taskbench/tasks/" + x["task"], d + "/w", d + "/grade.txt")
            print(x["task"], x["rep"], was, "->", x["ok"], flush=True)
    with open(out + "/grades.jsonl", "w") as f:
        f.writelines(json.dumps(x) + "\n" for x in g)
elif sys.argv[1] == "run":
    run(sys.argv[2], os.path.realpath(sys.argv[3]), sys.argv[4], sys.argv[5], os.path.realpath(sys.argv[6]))

#!/usr/bin/env python3
"""Labels a coding task for the capture gateway (v3.0.481). Python 3.9+ standard library and git; runs where the repository is.

  task.py start "what the task is" [--model NAME]     before the agent starts
  task.py end accept|edited|rejected [--test "CMD"] [--note TEXT]
  task.py survive                                     for tasks ended at least 7 days ago: share of their added lines still at HEAD

Server: CAPTURE_URL (default http://127.0.0.1:18343) and CAPTURE_KEY (the nginx key, when going through nginx).
State: ~/.coding-tasks.json. If the server cannot be reached the event stays there and is sent with the next command.
Requests belong to a task when they fall between its start and end and name its directory; nothing has to be set in the agent.
"""
import argparse
import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
import uuid

STATE = os.path.expanduser("~/.coding-tasks.json")
DIFF_LIMIT = 1 << 20


def git(*a, cwd=None):
    r = subprocess.run(["git", "-c", "core.quotepath=off", *a], cwd=cwd, capture_output=True, text=True, errors="replace")
    return r.stdout if r.returncode == 0 else ""


def load():
    try:
        with open(STATE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {"open": {}, "ended": [], "unsent": []}


def save(st):
    with open(STATE + ".tmp", "w") as f:
        json.dump(st, f)
    os.chmod(STATE + ".tmp", 0o600)
    os.replace(STATE + ".tmp", STATE)


def send(st, event):
    st["unsent"].append(event)
    while st["unsent"]:
        req = urllib.request.Request(os.environ.get("CAPTURE_URL", "http://127.0.0.1:18343").rstrip("/") + "/v1/capture/tasks", json.dumps(st["unsent"][0]).encode(), {"Content-Type": "application/json"})
        if os.environ.get("CAPTURE_KEY"):
            req.add_header("Authorization", "Bearer " + os.environ["CAPTURE_KEY"])
        try:
            urllib.request.urlopen(req, timeout=10).read()
        except OSError as e:
            print("kept for later, the server did not take it: %s" % e, file=sys.stderr)
            return
        st["unsent"].pop(0)


def tree(root):
    """The work tree as a git tree object, untracked files included, without touching the index."""
    index = os.path.join(root, git("rev-parse", "--git-dir", cwd=root).strip(), "capture-index")
    env = dict(os.environ, GIT_INDEX_FILE=index)
    subprocess.run(["git", "read-tree", "HEAD"], cwd=root, env=env, capture_output=True)
    subprocess.run(["git", "add", "-A"], cwd=root, env=env, capture_output=True)
    t = subprocess.run(["git", "write-tree"], cwd=root, env=env, capture_output=True, text=True).stdout.strip()
    if os.path.exists(index):
        os.remove(index)
    return t


def added(diff):
    out, path = [], None
    for line in diff.splitlines():
        if line.startswith("+++ "):
            path = line[6:] if line.startswith("+++ b/") else None
        elif path and line.startswith("+") and len(line[1:].strip()) > 3:
            out.append((path, line[1:].strip()))
    return out


def main():
    p = argparse.ArgumentParser()
    s = p.add_subparsers(dest="cmd", required=True)
    a = s.add_parser("start")
    a.add_argument("text")
    a.add_argument("--model")
    a = s.add_parser("end")
    a.add_argument("rating", choices=("accept", "edited", "rejected"))
    a.add_argument("--test")
    a.add_argument("--note")
    s.add_parser("survive")
    a = p.parse_args()
    st, now = load(), time.time()
    if a.cmd == "survive":
        for t in [t for t in st["ended"] if now - t["end"] > 7 * 86400]:
            have = {}
            for path, _ in t["added"]:
                if path not in have:
                    have[path] = {x.strip() for x in git("show", "HEAD:" + path, cwd=t["root"]).splitlines()} if os.path.isdir(t["root"]) else set()
            kept = sum(x in have[path] for path, x in t["added"])
            print("%s %d of %d lines" % (t["task"], kept, len(t["added"])))
            send(st, {"event": "survive", "task": t["task"], "at": now, "added": len(t["added"]), "kept": kept})
            st["ended"].remove(t)
        return save(st)
    root = git("rev-parse", "--show-toplevel").strip()
    if not root:
        sys.exit("not in a git repository")
    if a.cmd == "start":
        t = {"event": "start", "task": str(uuid.uuid4()), "start": now, "text": a.text, "model": a.model, "root": root, "host": socket.gethostname(),
             "remote": git("remote", "get-url", "origin", cwd=root).strip().rsplit("@", 1)[-1], "commit": git("rev-parse", "HEAD", cwd=root).strip(), "tree": tree(root)}
        st["open"][root] = t
        send(st, t)
        print("task", t["task"])
        return save(st)
    t = st["open"].pop(root, None)
    if not t:
        sys.exit("no open task here: run start first")
    diff = git("diff", t["tree"], tree(root), cwd=root)
    test = subprocess.run(a.test, shell=True, cwd=root).returncode if a.test else None
    send(st, {"event": "end", "task": t["task"], "end": now, "rating": a.rating, "note": a.note, "test": a.test, "test_rc": test, "commit": git("rev-parse", "HEAD", cwd=root).strip(),
              "diff": diff[:DIFF_LIMIT], "diff_bytes": len(diff)})
    st["ended"].append({"task": t["task"], "end": now, "root": root, "added": added(diff)[:5000]})
    save(st)
    print("task %s %s, %d lines added, test %s" % (t["task"], a.rating, len(added(diff)), test))


if __name__ == "__main__":
    main()

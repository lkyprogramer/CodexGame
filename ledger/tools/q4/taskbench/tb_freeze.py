#!/usr/bin/env python3
"""Task bench, step 4: freezes a version of the task set. On the 4090.
  tb_freeze.py <name> <out.json> <merged.jsonl[:task,...]> ...     the records of each file (of the named tasks only, when given; a leading ! leaves the named tasks out)
One entry a task: tier, hash of its files, passes of the calibration, medians. Texts of the tasks are never written; the private ones (tier P) are on the 4090 only."""
import collections, hashlib, json, os, statistics as st, sys

H = os.path.expanduser("~")
LONG = {"s01-payment-module", "s11-write-tests", "t03-create-entry-leak", "t08-query-pool"}


DIRS = os.environ.get("TASK_DIRS", "tasks").split(",")  # v2: TASK_DIRS=v2,v2g3


def sha(t):
    d = next((d for d in ("%s/taskbench/%s/%s" % (H, x, t) for x in DIRS) if os.path.isdir(d)), "")
    if d:
        fs = [os.path.join(p, f) for p, _, n in os.walk(d, followlinks=True) for f in n if "__pycache__" not in p and "/node_modules" not in p]
        lines = sorted("%s  %s" % (hashlib.sha256(open(f, "rb").read()).hexdigest(), os.path.relpath(f, d)) for f in fs)
    else:
        lines = sorted(l.strip() for l in open(H + "/glimmer/g3/tasks.sha256") if t in l)
    assert lines, t
    return hashlib.sha256("\n".join(lines).encode()).hexdigest(), len(lines)


def tier(t):
    return "A" if t[0] == "a" else "P" if t[0] == "j" else "C" if t[0] == "c" or t in LONG else "B"


D = collections.defaultdict(list)
for a in sys.argv[3:]:
    f, _, names = a.partition(":")
    out = names.startswith("!")
    names = set(filter(None, names.lstrip("!").split(",")))
    for r in map(json.loads, open(os.path.expanduser(f))):
        if not names or (r["task"] in names) != out:
            D[r["task"]].append(r)
T = []
for t, v in sorted(D.items()):
    h, n = sha(t)
    m = lambda k: round(st.median(r[k] or 0 for r in v), 1)
    T.append({"task": t, "tier": tier(t), "sha256": h, "files": n, "ok": sum(r["ok"] for r in v), "n": len(v), "wall_s": m("wall_s"), "model_s": m("model_s"),
              "requests": m("requests"), "out": m("out"), "out_think": m("out_think"), "in_new": m("in_new"), "peak_ctx": m("peak_ctx")})
R = [r for v in D.values() for r in v]
tot = {}
for g in ("all", "A", "B", "C", "P"):
    v = [r for r in R if g in ("all", tier(r["task"]))]
    ok = sum(r["ok"] for r in v)
    s = lambda k: sum(r[k] or 0 for r in v)
    tot[g] = {"tasks": len({r["task"] for r in v}), "attempts": len(v), "ok": ok, **{k + "_per_solved": round(s(x) / ok, 1) for k, x in (("wall_s", "wall_s"), ("model_s", "model_s"), ("tool_s", "tool_s"), ("out", "out"), ("out_think", "out_think"), ("in_new", "in_new"))},
              "timeouts": sum(r["timeout"] for r in v)}
json.dump({"suite": sys.argv[1], "tasks": T, "totals": tot}, open(sys.argv[2], "w"), indent=1)
for g, x in tot.items():
    print(g, x)

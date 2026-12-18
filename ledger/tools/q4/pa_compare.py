"""pi acceptance (v3.0.453): greedy (pi's default, no sampling fields) against the release sampling on the same task set, from
requests.csv and tasks.txt of two run dirs written by q4_pa_run_v2/v3.sh and pa_analyze.py. Per task group: tasks and those that did
not end by themselves, wall, requests, output and thinking tokens, decode ms per output token; then each failed task.
usage: python3 -IB pa_compare.py <greedy run dir> <sampled run dir>"""
import csv, collections, sys

def load(o):
    tasks = []
    for l in open(o + "/tasks.txt"):
        f = l.split()
        if f and not l.startswith("check"):
            a = dict(x.split("=", 1) for x in f[1:] if "=" in x)
            tasks.append((f[0], a["rc"], float(a["wall"]), int(a["requests"])))
    rows = list(csv.DictReader(open(o + "/requests.csv")))
    return tasks, rows

for label, o in (("greedy", sys.argv[1]), ("sampled", sys.argv[2])):
    tasks, rows = load(o)
    g = collections.defaultdict(lambda: [0, 0, 0.0, 0.0, 0, 0, 0, 0.0])
    for n, rc, wall, req in tasks:
        a = g[n.split(".")[0]]
        a[0] += 1; a[1] += rc != "0"; a[2] += wall
        if rc == "0":
            a[3] += wall; a[4] += req
    for r in rows:
        if r["task"].startswith("stopped_"):
            continue
        a = g[r["task"].split(".")[0]]
        a[5] += int(r["out"]); a[6] += int(r["think"]); a[7] += float(r["decode_ms"])
    print(label, o.rstrip("/").split("/")[-1])
    for k in sorted(g):
        t, f, w, wo, q, out, th, dec = g[k]
        print("  %-8s tasks %2d (failed %d)  wall %6.1f s (tasks that ended: %6.1f s, %4d requests, output %6d tokens, thinking %4.1f%%, decode %.2f ms/token)" % (k, t, f, w, wo, q, out, 100.0 * th / out if out else 0, dec / out if out else 0))
    for n, rc, wall, req in tasks:
        if rc != "0":
            rs = [r for r in rows if r["task"] == "stopped_" + n.replace(".", "_")]
            print("  failed %s rc=%s wall %.1f s requests %d output %d tokens, longest thinking %d, finish length %d" % (
                n, rc, wall, req, sum(int(r["out"]) for r in rs), max(int(r["think"]) for r in rs), sum(r["finish"] == "length" for r in rs)))

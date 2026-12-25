#!/usr/bin/env python3
"""Task bench, step 3: builds the light tasks (tier A) from pinned public sources. Runs on the 4090; standard library only.
usage: tb_light.py <src dir> <out dir> [pyyaml dir]
  <src dir>: sonar/ (InfronAI/Sonar 7a73378d), kbench/ (ahtx/kindi-bench aeac89aa), pinch/ (pinchbench/skill), tb1/ (harbor-framework/terminal-bench-1), see fetch.sh
Each task: prompt.md (the source's own text), repo/ (what the agent sees, mounted at /app), hidden/check.py (exit 0 = solved), solution/solve.sh.
The sources' texts are not kept in our repository: Terminal-Bench asks that its data stay out of training corpora."""
import json, os, re, shutil, subprocess, sys

src, out = os.path.realpath(sys.argv[1]), os.path.realpath(sys.argv[2])
yaml = sys.argv[3] if len(sys.argv) > 3 else None
SONAR = ["repair-cursor-page", "repair-expiring-cache", "apply-settings", "resolve-profiles", "latest-readings", "unpaid-invoices", "merge-customer-csv", "pivot-sales", "section-index", "bucket-events", "audit-placeholders"]
KBENCH = ["fixcsvsum", "fixavg", "editport", "topip", "dedupe", "gitinit"]
PINCH = {"access_log_anomaly": {}, "cicd_pipeline_debug": {}, "k8s_debugging": {}, "multi_file_refactoring": {}}
TB1 = ["analyze-access-logs", "heterogeneous-dates", "log-summary", "jq-data-processing", "npm-conflict-resolution"]
EXTRA = os.path.expanduser("~/taskbench/extra")  # made by extra.sh: node 20.19.3, yq with its libraries


def rd(p):
    return open(p, encoding="utf-8").read()


def wr(p, s):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, "w", encoding="utf-8").write(s)


def new(name, source, prompt, limit=600):
    d = os.path.join(out, name)
    shutil.rmtree(d, ignore_errors=True)
    for x in ("repo", "hidden", "solution"):
        os.makedirs(os.path.join(d, x))
    wr(d + "/prompt.md", prompt.strip() + "\n")
    wr(d + "/task.json", json.dumps({"grade": "script", "tier": "A", "source": source, "limit_s": limit}, indent=1) + "\n")
    return d


for t in SONAR:
    s = [os.path.join(r, t) for r in (os.path.join(src, "sonar/suites/datasets", x) for x in os.listdir(src + "/sonar/suites/datasets")) if os.path.isdir(os.path.join(r, t))]
    assert len(s) == 1, t
    s = s[0]
    d = new("a-sonar-" + t, "sonar", rd(s + "/instruction.md"))
    for f in os.listdir(s + "/environment"):
        if f != "Dockerfile":
            shutil.copy(os.path.join(s, "environment", f), d + "/repo/")
    for f in os.listdir(s + "/tests"):
        shutil.copy(os.path.join(s, "tests", f), d + "/hidden/")
    wr(d + "/hidden/check.py", "import os, subprocess, sys\nos.environ['SONAR_EVAL_REWARD_DIR'] = '/tmp/reward'\nsubprocess.run(['sh', '/hidden/test.sh'], cwd='/app')\nsys.exit(0 if open('/tmp/reward/reward.txt').read().strip() == '1' else 1)\n")
    for f in os.listdir(s + "/solution"):
        shutil.copy(os.path.join(s, "solution", f), d + "/solution/")

sys.path.insert(0, src + "/kbench")
from kbench import tasks as kt  # noqa: E402
for t in KBENCH:
    k = kt.TASK[t]
    d = new("a-kbench-" + t, "kbench", k["prompt"])
    for f, text in k["setup_files"].items():
        wr(os.path.join(d, "repo", f), text)
    if k["setup_cmd"]:
        subprocess.run(["bash", "-c", k["setup_cmd"]], cwd=d + "/repo", check=True)
    wr(d + "/hidden/tests.py", k["tests"])
    wr(d + "/hidden/check.py", "import subprocess, sys\nr = subprocess.run([sys.executable, '-c', open('/hidden/tests.py').read()], cwd='/app', capture_output=True, text=True, timeout=120)\nprint(r.stdout, r.stderr)\nsys.exit(1 if r.returncode or 'FAIL' in r.stdout else 0)\n")
    for f, text in k["solution_files"].items():
        wr(os.path.join(d, "solution/files", f), text)
    wr(d + "/solution/solve.sh", "set -e\n" + ("cp -r /solution/files/. /app/\n" if k["solution_files"] else "") + (k["solution_cmd"] or "") + "\n")

SOLVE = {
    "access_log_anomaly": "cat > anomaly_report.json <<'E'\n" + json.dumps([
        {"badge_id": "1042", "anomaly_type": "impossible_travel", "description": "HQ at 08:05:33 and Annex at 08:05:58"},
        {"badge_id": "2371", "anomaly_type": "after_hours_restricted", "description": "server room at 02:17:44"},
        {"badge_id": "3819", "anomaly_type": "repeated_denials", "description": "4 DENIED between 14:22:11 and 14:23:32"}]) + "\nE\n",
    "cicd_pipeline_debug": r'''python3 - <<'E'
import glob
p = ".github/workflows/ci.yml"
s = open(p).read()
s = s.replace("ubuntu-latst", "ubuntu-latest").replace("if: matrix.node-version == 20\n", "if: matrix.node-version == '20'\n")
a, b = s.split("  deploy:\n")
b = b.replace("      - uses: actions/setup-node@v4\n        with:\n          node-version: 20\n      - run: npm ci\n      - run: npm run build\n", "      - uses: actions/download-artifact@v4\n        with:\n          name: build-output\n          path: dist/\n")
b = b.replace("        env:\n          DEPLOY_TOKEN: ${{ secrets.DEPLOY_TOKEN }}\n", "")
open(p, "w").write(a + "  deploy:\n" + b)
E
''',
    "k8s_debugging": r'''python3 - <<'E'
s = open("deployment.yml").read()
s = s.replace("web-api-frontend", "web-api").replace('memory: "64Mi"', 'memory: "256Mi"').replace("targetPort: 3000", "targetPort: 8080")
s = s.replace('              value: "s3cret_password_123"\n', "              valueFrom:\n                secretKeyRef:\n                  name: web-api-secrets\n                  key: db-password\n")
open("deployment.yml", "w").write(s)
E
''',
    "multi_file_refactoring": "sed -i 's/calculate_total_price/compute_order_total/g' *.py\n",
}
for t in PINCH:
    s = rd(src + "/pinch/tasks/task_%s.md" % t)
    head, body = s.split("---\n", 2)[1:]
    m = re.search(r"^## Prompt\n(.*?)(?=^(?:---|## ))", body, re.S | re.M)
    d = new("a-pinch-" + t.replace("_", "-"), "pinchbench", m[1])
    for a, b in re.findall(r"- source: (\S+)\n\s+dest: (\S+)", head):
        wr(os.path.join(d, "repo", b), rd(os.path.join(src, "pinch/assets", a)))
    for p, text in re.findall(r'- path: "?([^"\n]+)"?\n    content: \|\n((?:      .*\n|\n)+)', head):
        wr(os.path.join(d, "repo", p), re.sub(r"^      ", "", text, flags=re.M))
    assert os.listdir(d + "/repo"), t
    code = re.search(r"## Automated Checks\n+`{3}python\n(.*?)\n`{3}", body, re.S)[1]
    wr(d + "/hidden/check.py", "import sys\nsys.path.insert(0, '/hidden')\n" + code + "\n\nr = grade([], '/app')\nprint(r)\nsys.exit(0 if r and all(v == 1.0 for v in r.values()) else 1)\n")
    if yaml:
        shutil.copytree(yaml, d + "/hidden/yaml", ignore=shutil.ignore_patterns("*.so", "__pycache__"))
    wr(d + "/solution/solve.sh", "set -e\n" + SOLVE[t])

RUN = """import importlib.util, sys, traceback, types
try:
    import pytest
except ImportError:
    def fail(m=''): raise AssertionError(m)
    sys.modules['pytest'] = types.SimpleNamespace(fail=fail)
s = importlib.util.spec_from_file_location('t', '/hidden/test_outputs.py')
m = importlib.util.module_from_spec(s)
s.loader.exec_module(m)
bad = n = 0
for k, f in list(vars(m).items()):
    if k.startswith('test_') and callable(f):
        n += 1
        try:
            f()
        except BaseException:
            bad += 1
            traceback.print_exc()
print(n, 'tests', bad, 'failed')
sys.exit(1 if bad or not n else 0)
"""
HET = """python3 - <<'E'
import csv, datetime as D
def day(s):
    s = s.strip().replace('/', '-').split(' ')[0]
    for f in ('%Y-%m-%d', '%m-%d-%Y', '%m-%d-%y'):
        try: return D.datetime.strptime(s, f).date()
        except ValueError: pass
    raise SystemExit('date ' + s)
def load(p): return {day(r['date']): float(r['temperature']) for r in csv.DictReader(open(p))}
h, l = load('daily_temp_sf_high.csv'), load('daily_temp_sf_low.csv')
d = [h[k] - l[k] for k in h if k in l]
open('avg_temp.txt', 'w').write(str(sum(d) / len(d)))
E
"""
for t in TB1:
    s = src + "/tb1/" + t
    y = rd(s + "/task.yaml")
    m = re.search(r"^instruction: \|-?\n((?:  .*\n|\n)+)", y, re.M)
    d = new("a-tb1-" + t, "terminal-bench-1", re.sub(r"^  ", "", m[1], flags=re.M))
    for f in ("access_log",):
        if os.path.exists(s + "/" + f):
            shutil.copy(s + "/" + f, d + "/repo/")
    if os.path.isdir(s + "/logs"):
        shutil.copytree(s + "/logs", d + "/repo/logs")
    if os.path.isdir(s + "/task-deps"):
        shutil.copytree(s + "/task-deps", d + "/repo", dirs_exist_ok=True)
    j = json.load(open(d + "/task.json"))
    if t == "jq-data-processing":
        os.remove(d + "/repo/generate_data.py")
        for f in ("users.json", ".auto_gen_key.dat"):
            shutil.copy(EXTRA + "/jq/" + f, d + "/repo/")
        j.update(mounts=["~/taskbench/extra/yq:/opt/yq:ro"], env={"PATH": "/opt/yq/bin:/opt/node/bin:/usr/local/bin:/usr/bin:/bin", "PYTHONPATH": "/opt/yq/lib"})
    if t == "npm-conflict-resolution":
        shutil.copytree(s + "/client/task-deps", d + "/repo", dirs_exist_ok=True)
        with open(d + "/prompt.md", "a") as f:
            f.write("\nNode.js 20.19.3 with npm is already installed here, and npm is set to a registry that works. There is no other network.\n")
        j.update(npm=True, limit_s=900, mounts=["~/taskbench/extra/node20:/opt/node20:ro"], env={"PATH": "/opt/node20/bin:/usr/local/bin:/usr/bin:/bin", "npm_config_registry": "http://127.0.0.1:4873", "npm_config_audit": "false", "npm_config_fund": "false", "npm_config_update_notifier": "false"})
    wr(d + "/task.json", json.dumps(j, indent=1) + "\n")
    shutil.copy(s + "/tests/test_outputs.py", d + "/hidden/")
    wr(d + "/hidden/check.py", RUN)
    wr(d + "/solution/solve.sh", HET if t == "heterogeneous-dates" else re.sub(r"(?m)^(rm -f /etc|rm -f /usr|curl|apt-get).*$", "", rd(s + "/solution.sh")))
print(len(os.listdir(out)), "tasks in", out)

#!/usr/bin/env python3
"""T63-A: one CPU-only CLI for frozen case lists, receipts and offline re-checks (05 section 7).

  lab.py plan   RECIPE PLAN_DIR          freeze the case list (ids, inputs, expected outcome, controls, blobs)
  lab.py run    PLAN_DIR RUN_DIR         execute every case and write the receipt (six files)
  lab.py verify PLAN_DIR RUN_DIR         offline check; exit 1 on any missing / duplicate / changed item
  lab.py replay PLAN_DIR RUN_DIR NEW_DIR rerun into a new directory and compare with the old outcomes

A receipt is accepted only if the plan still equals the case list its recipe emits, it covers exactly
those case ids once each, every negative control failed, at least one control exists, and every
file hash matches.
"""
import argparse, hashlib, json, platform, sys, time
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path

HERE = Path(__file__).resolve().parent
RECIPES = ("t62", "t53")
RUN_FILES = ("run.json", "metrics.json", "positions.jsonl", "stdout.log", "stderr.log")


def canon(x):
    return json.dumps(x, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def load_recipe(name):
    if name not in RECIPES:
        raise ValueError("unknown recipe " + name)
    sys.path.insert(0, str(HERE))
    import importlib
    return importlib.import_module("recipe_" + name)


def blobs(recipe):
    """SHA-256 of every file whose change invalidates the recipe's results."""
    out = {}
    for path in recipe.FILES:
        p = (HERE.parent / path).resolve()
        out[path] = sha(p.read_bytes())
    return out


def make_plan(name):
    recipe = load_recipe(name)
    cases = []
    for c in recipe.cases():
        cases.append({"id": c["id"], "input_sha256": sha(canon(c["input"])), "expect": c["expect"],
                      "control": bool(c.get("control"))})
    ids = [c["id"] for c in cases]
    if len(ids) != len(set(ids)):
        raise ValueError("recipe emits duplicate case ids")
    if not any(c["control"] for c in cases):
        raise ValueError("recipe has no negative control")
    if any(c["control"] != (c["expect"] == "must_fail") for c in cases):
        raise ValueError("control flag must equal expect == must_fail")
    cases.sort(key=lambda c: c["id"])
    body = {"schema": 1, "recipe": name, "n_cases": len(cases), "n_controls": sum(c["control"] for c in cases),
            "blobs": blobs(recipe), "cases": cases}
    body["plan_id"] = sha(canon(body))
    return body


def read_plan(plan_dir):
    plan = json.loads((Path(plan_dir) / "plan.json").read_text())
    body = {k: v for k, v in plan.items() if k != "plan_id"}
    if sha(canon(body)) != plan.get("plan_id"):
        raise ValueError("plan.json does not match its plan_id")
    return plan


def plan_problems(plan):
    """A plan is not trusted: its case list must equal what the recipe emits today."""
    problems = []
    ids = [c["id"] for c in plan["cases"]]
    if len(ids) != len(set(ids)):
        problems.append("plan repeats a case id")
    if not any(c["control"] for c in plan["cases"]):
        problems.append("plan has no negative control")
    fresh = make_plan(plan["recipe"])
    if plan["cases"] != fresh["cases"] or any(plan.get(k) != fresh[k] for k in ("schema", "n_cases", "n_controls")):
        problems.append("plan differs from the cases its recipe emits")
    return problems


def cmd_plan(args):
    out = Path(args.plan_dir)
    out.mkdir(parents=True)  # a plan directory is never overwritten
    plan = make_plan(args.recipe)
    (out / "plan.json").write_text(json.dumps(plan, indent=1, ensure_ascii=False) + "\n")
    print("plan", plan["plan_id"], "cases", plan["n_cases"], "controls", plan["n_controls"])


def execute(plan):
    """Run every case in plan order. Returns (rows, stdout, stderr)."""
    recipe = load_recipe(plan["recipe"])
    inputs = {c["id"]: c["input"] for c in recipe.cases()}
    so, se = StringIO(), StringIO()
    rows = []
    with redirect_stdout(so), redirect_stderr(se):
        for c in plan["cases"]:
            if sha(canon(inputs[c["id"]])) != c["input_sha256"]:
                raise ValueError("input of %s differs from the frozen plan" % c["id"])
            row = {"id": c["id"], "input_sha256": c["input_sha256"]}
            try:
                row["outcome"], row["detail"] = recipe.execute(inputs[c["id"]])
            except Exception as error:  # an execution error is a failure, never a silent pass
                row["outcome"], row["detail"] = "error", repr(error)[:200]
            rows.append(row)
    return rows, so.getvalue(), se.getvalue()


def metrics_of(plan, rows):
    """Everything in metrics.json is derived from the plan and the rows alone."""
    recipe = load_recipe(plan["recipe"])
    by_id = {r["id"]: r for r in rows}
    agg = {"cases": len(rows), "pass": 0, "fail": 0, "error": 0, "controls_caught": 0, "controls_missed": 0}
    for c in plan["cases"]:
        o = by_id[c["id"]]["outcome"]
        agg[{"pass": "pass", "fail": "fail", "error": "error"}[o]] += 1
        if c["control"]:
            agg["controls_caught" if o == "fail" else "controls_missed"] += 1
    good = agg["controls_missed"] == 0 and agg["error"] == 0 and all(
        by_id[c["id"]]["outcome"] == ("fail" if c["control"] else "pass") for c in plan["cases"])
    return {"counts": agg, "verdict": "PASS" if good else "FAIL", "summary": recipe.summary(rows)}


def cmd_run(args):
    plan = read_plan(args.plan_dir)
    bad = plan_problems(plan)
    if bad:
        raise ValueError("; ".join(bad))
    if plan["blobs"] != blobs(load_recipe(plan["recipe"])):
        raise ValueError("tool files changed since the plan was frozen")
    out = Path(args.run_dir)
    out.mkdir(parents=True)
    t0 = time.time()
    rows, stdout, stderr = execute(plan)
    metrics = metrics_of(plan, rows)
    run = {"schema": 1, "mode": "CPU", "recipe": plan["recipe"], "plan_id": plan["plan_id"],
           "platform": platform.system(), "python": platform.python_version(),
           "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t0)),
           "not_applicable": ["template_hash", "rendered_token_ids_hash", "add_generation_prompt",
                              "special_token_policy", "eos_policy", "reasoning_mode"]}
    (out / "run.json").write_text(json.dumps(run, indent=1, sort_keys=True) + "\n")
    (out / "metrics.json").write_text(json.dumps(metrics, indent=1, sort_keys=True) + "\n")
    (out / "positions.jsonl").write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in rows))
    (out / "stdout.log").write_text(stdout)
    (out / "stderr.log").write_text(stderr)
    (out / "evidence.sha256").write_text("".join(
        "%s  %s\n" % (sha((out / f).read_bytes()), f) for f in RUN_FILES))
    print("run", plan["plan_id"], "verdict", metrics["verdict"])
    return 0 if metrics["verdict"] == "PASS" else 1


def verify(plan_dir, run_dir):
    """All problems of a receipt, as strings; empty means accepted."""
    plan = read_plan(plan_dir)
    problems = plan_problems(plan)
    run_dir = Path(run_dir)
    for name in RUN_FILES + ("evidence.sha256",):
        if not (run_dir / name).is_file():
            problems.append("missing file " + name)
    if problems:
        return problems
    listed = {}
    for line in (run_dir / "evidence.sha256").read_text().splitlines():
        digest, _, name = line.partition("  ")
        if name in listed:
            problems.append("duplicate evidence entry " + name)
        listed[name] = digest
    if set(listed) != set(RUN_FILES):
        problems.append("evidence entries differ from the required files")
    for name, digest in listed.items():
        path = run_dir / name
        if not path.is_file() or sha(path.read_bytes()) != digest:
            problems.append("hash mismatch " + name)
    if problems:
        return problems
    run = json.loads((run_dir / "run.json").read_text())
    if run.get("plan_id") != plan["plan_id"] or run.get("recipe") != plan["recipe"]:
        problems.append("run does not belong to this plan")
    if plan["blobs"] != blobs(load_recipe(plan["recipe"])):
        problems.append("tool files changed since the plan was frozen")
    rows = []
    seen = set()
    for line in (run_dir / "positions.jsonl").read_text().splitlines():
        row = json.loads(line)
        if row["id"] in seen:
            problems.append("duplicate row " + row["id"])
        seen.add(row["id"])
        rows.append(row)
    expected = {c["id"]: c for c in plan["cases"]}
    if seen != set(expected):
        problems.append("missing cases: %s" % sorted(set(expected) - seen)[:3])
        problems.append("unexpected cases: %s" % sorted(seen - set(expected))[:3])
    for row in rows:
        c = expected.get(row["id"])
        if c is None:
            continue
        if row.get("input_sha256") != c["input_sha256"]:
            problems.append("input hash differs: " + row["id"])
        want = "fail" if c["control"] else "pass"
        if row.get("outcome") != want:
            problems.append(("negative control did not fail: " if c["control"] else "case failed: ") + row["id"])
    metrics = json.loads((run_dir / "metrics.json").read_text())
    if not problems and metrics != metrics_of(plan, rows):
        problems.append("metrics.json does not match the rows")
    if not problems and metrics.get("verdict") != "PASS":
        problems.append("verdict is " + str(metrics.get("verdict")))
    return problems


def cmd_verify(args):
    problems = verify(args.plan_dir, args.run_dir)
    for p in problems:
        print("REJECT", p)
    print("VERIFY", "FAIL" if problems else "PASS")
    return 1 if problems else 0


def cmd_replay(args):
    plan = read_plan(args.plan_dir)
    old_problems = verify(args.plan_dir, args.run_dir)
    args2 = argparse.Namespace(plan_dir=args.plan_dir, run_dir=args.new_dir)
    rc = cmd_run(args2)
    old = {json.loads(l)["id"]: json.loads(l)["outcome"]
           for l in (Path(args.run_dir) / "positions.jsonl").read_text().splitlines()}
    new = {json.loads(l)["id"]: json.loads(l)["outcome"]
           for l in (Path(args.new_dir) / "positions.jsonl").read_text().splitlines()}
    diff = sorted(k for k in old.keys() | new.keys() if old.get(k) != new.get(k))
    print("replay", "identical" if not diff and not old_problems else "DIFFERENT", "cases", len(new))
    for k in diff[:5]:
        print("  ", k, old.get(k), new.get(k))
    return 0 if not diff and not old_problems and rc == 0 else 1


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan"); p.add_argument("recipe", choices=RECIPES); p.add_argument("plan_dir")
    p = sub.add_parser("run"); p.add_argument("plan_dir"); p.add_argument("run_dir")
    p = sub.add_parser("verify"); p.add_argument("plan_dir"); p.add_argument("run_dir")
    p = sub.add_parser("replay"); p.add_argument("plan_dir"); p.add_argument("run_dir"); p.add_argument("new_dir")
    args = ap.parse_args(argv)
    try:
        return {"plan": cmd_plan, "run": cmd_run, "verify": cmd_verify, "replay": cmd_replay}[args.cmd](args) or 0
    except (ValueError, OSError, KeyError, json.JSONDecodeError) as error:
        print("ERROR", error, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Materialize frozen T60 tiny inputs and independently verify AT002's file submission."""
import argparse
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

MANIFEST = Path(__file__).with_name("tiny.json")
AT002_EDIT = "app/config.py"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def snapshot(root):
    """Relative regular-file paths, executable bit and content hash."""
    if root.is_symlink() or not root.is_dir():
        raise ValueError(f"not a task directory: {root}")
    files = {}
    for path in sorted(root.rglob("*")):
        info = path.lstat()
        if stat.S_ISDIR(info.st_mode):
            continue
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError(f"non-regular or linked file: {path.relative_to(root)}")
        files[path.relative_to(root).as_posix()] = [
            bool(info.st_mode & stat.S_IXUSR), digest(path.read_bytes()),
        ]
    return files


def tree_digest(root):
    return digest(json.dumps(snapshot(root), sort_keys=True, separators=(",", ":")).encode())


def case_inputs(qcb_root, case):
    task = qcb_root / "tasks" / case["case_id"]
    for name in ("task.json", "prompt.md"):
        if digest((task / name).read_bytes()) != case["sha256"][name]:
            raise ValueError(f"{case['case_id']} input hash mismatch: {name}")
    for name in ("workspace", "hidden_tests"):
        if tree_digest(task / name) != case["sha256"][name]:
            raise ValueError(f"{case['case_id']} input hash mismatch: {name}")
    return task


def verify_at002(task, submitted, timeout):
    original = snapshot(task / "workspace")
    actual = snapshot(submitted)
    delivery = {
        "artifact_correct": False,
        "changed_files": sorted(p for p in original.keys() | actual.keys() if original.get(p) != actual.get(p)),
    }
    if any(path != AT002_EDIT for path in delivery["changed_files"]) or AT002_EDIT not in actual:
        return {**delivery, "error": "AT002 permits modifying only the existing app/config.py"}
    if actual[AT002_EDIT][0] != original[AT002_EDIT][0]:
        return {**delivery, "error": "AT002 source executable bit changed"}

    # Copy only the permitted source file into a fresh starter workspace.
    source = (submitted / AT002_EDIT).read_bytes()
    if digest(source) != actual[AT002_EDIT][1]:
        return {**delivery, "error": "submitted file changed during collection"}
    with tempfile.TemporaryDirectory(prefix="t60-at002-verify-") as tmp:
        scratch = Path(tmp)
        replay = scratch / "workspace"
        shutil.copytree(task / "workspace", replay)
        (replay / AT002_EDIT).write_bytes(source)
        hidden = scratch / "test_task.py"
        shutil.copyfile(task / "hidden_tests/test_task.py", hidden)
        argv = [sys.executable, "-I", "-B", "-S", "-c",
                "import runpy, sys; sys.path.insert(0, sys.argv[1]); "
                "sys.argv = [sys.argv[2], '-v']; runpy.run_path(sys.argv[0], run_name='__main__')",
                str(replay), str(hidden)]
        try:
            result = subprocess.run(argv, cwd=replay, env={"PATH": os.defpath, "HOME": str(scratch)},
                                    timeout=timeout, capture_output=True, text=True)
        except subprocess.TimeoutExpired:
            return {**delivery, "verifier_exit_code": 124, "error": "hidden verifier timed out"}
    expected = {"test_precedence_explicit_falsy", "test_none_is_missing", "test_unknown"}
    passing = set(re.findall(r"^(test_\w+) \(__main__\.Tests\.\1\) \.\.\. ok$", result.stderr, re.MULTILINE))
    complete = re.search(r"^Ran 3 tests? in ", result.stderr, re.MULTILINE) and result.stderr.rstrip().endswith("\nOK")
    return {
        **delivery,
        "artifact_correct": bool(delivery["changed_files"] and result.returncode == 0 and passing == expected and complete),
        "source_sha256": actual[AT002_EDIT][1],
        "verifier_exit_code": result.returncode,
        "hidden_tests_passed": len(passing),
        "hidden_tests_expected": len(expected),
        "verifier_stderr": result.stderr[-8000:],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--qcb-root", type=Path, required=True)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check")
    materialize = commands.add_parser("materialize")
    materialize.add_argument("case_id")
    materialize.add_argument("workspace", type=Path)
    verify = commands.add_parser("verify-at002")
    verify.add_argument("workspace", type=Path)
    args = parser.parse_args()
    manifest = json.loads(MANIFEST.read_text())
    cases = {case["case_id"]: case for case in manifest["cases"]}
    qcb_root = args.qcb_root.resolve()
    response = {"scope": "AT002_artifact_only" if args.command == "verify-at002" else "frozen_input"}
    try:
        if len(cases) != 8 or len(manifest["cases"]) != 8:
            raise ValueError("expected eight distinct frozen cases")
        if digest((qcb_root / "MANIFEST.sha256").read_bytes()) != manifest["source"]["package_manifest_sha256"]:
            raise ValueError("QCB package manifest hash mismatch")
        if args.command == "check":
            for case in cases.values():
                case_inputs(qcb_root, case)
            response.update({"case_ids": list(cases), "inputs_checked": 8})
        elif args.command == "materialize":
            if args.case_id not in cases:
                raise ValueError(f"case is not in the frozen manifest: {args.case_id}")
            task = case_inputs(qcb_root, cases[args.case_id])
            shutil.copytree(task / "workspace", args.workspace)
            response.update({"case_id": args.case_id, "workspace": str(args.workspace.resolve()),
                             "prompt": str(task / "prompt.md")})
        else:
            task = case_inputs(qcb_root, cases["AT002"])
            response.update({"case_id": "AT002", **verify_at002(task, args.workspace, manifest["budget"]["verifier_seconds"])})
    except (OSError, ValueError) as error:
        response["error"] = str(error)
    print(json.dumps(response, ensure_ascii=False, sort_keys=True))
    if args.command == "verify-at002" and "error" not in response:
        return 0 if response["artifact_correct"] else 1
    return 2 if "error" in response else 0


if __name__ == "__main__":
    sys.exit(main())

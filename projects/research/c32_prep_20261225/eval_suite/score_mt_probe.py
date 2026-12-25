#!/usr/bin/env python3
"""Offline sandboxed scorer & paired statistical engine for mt_probe_v1.

CLI usage:
  python3 score_mt_probe.py --dataset mt_pilot.jsonl --predictions cand.jsonl \
      [--baseline base.jsonl] [--out report.json] [--bootstrap-resamples 10000] [--seed 4090]

Pure Python standard library; compatible with Python 3.11+.
"""

from __future__ import annotations

import argparse
import ast
import json
import math
import random
import re
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

OUTCOME_CATEGORIES = (
    "PASS",
    "WRONG_VALUE",
    "INVALID_TRAJECTORY",
    "TEST_FAIL",
    "PARSE_OR_SYNTAX_ERROR",
    "TRUNCATED_IN_THINK",
    "TRUNCATED_OUTPUT",
    "TIMEOUT",
    "UNSAFE_CODE",
)

SAFE_IMPORT_MODULES = frozenset({
    "bisect",
    "collections",
    "functools",
    "heapq",
    "itertools",
    "math",
    "operator",
    "re",
    "string",
    "typing",
})

FORBIDDEN_MODULES = frozenset({
    "asyncio",
    "builtins",
    "code",
    "codeop",
    "ctypes",
    "fcntl",
    "ftplib",
    "gc",
    "glob",
    "http",
    "importlib",
    "inspect",
    "io",
    "marshal",
    "multiprocessing",
    "nt",
    "os",
    "pathlib",
    "pickle",
    "posix",
    "pty",
    "resource",
    "shutil",
    "signal",
    "smtplib",
    "socket",
    "subprocess",
    "sys",
    "tempfile",
    "threading",
    "urllib",
})

FORBIDDEN_NAMES = frozenset({
    "__import__",
    "breakpoint",
    "compile",
    "delattr",
    "dir",
    "eval",
    "exec",
    "getattr",
    "globals",
    "input",
    "locals",
    "memoryview",
    "open",
    "setattr",
    "vars",
})

FENCE_RE = re.compile(r"```(?:[A-Za-z0-9_+-]+)?\s*\n(.*?)```", re.DOTALL)
CODE_FENCE_RE = re.compile(r"```(?:python|py)?\s*\n(.*?)```", re.DOTALL | re.IGNORECASE)
JSON_FENCE_RE = re.compile(r"```(?:json)?\s*\n(.*?)```", re.DOTALL | re.IGNORECASE)

SANDBOX_TIMEOUT_SEC = 2.0

_RUNNER_TEMPLATE = r'''
import json
import sys

def decode_val(value):
    if isinstance(value, list):
        return [decode_val(v) for v in value]
    if isinstance(value, dict):
        if len(value) == 1 and "__tuple__" in value:
            return tuple(decode_val(v) for v in value["__tuple__"])
        return {k: decode_val(v) for k, v in value.items()}
    return value

def strict_eq(a, b):
    if type(a) is not type(b):
        return False
    if isinstance(a, (list, tuple)):
        return len(a) == len(b) and all(strict_eq(x, y) for x, y in zip(a, b))
    if isinstance(a, dict):
        if set(a.keys()) != set(b.keys()):
            return False
        return all(strict_eq(a[k], b[k]) for k in a)
    return a == b

def main():
    payload = json.loads(sys.stdin.read())
    code = payload["code"]
    fn_name = payload["fn_name"]
    tests = payload["tests"]
    ns = {}
    try:
        exec(compile(code, "<candidate>", "exec"), ns, ns)
    except Exception as exc:
        print(json.dumps({
            "status": "exec_error",
            "error_type": type(exc).__name__,
            "error": str(exc)[:200],
            "passed": 0,
            "total": len(tests),
        }))
        return
    fn = ns.get(fn_name)
    if not callable(fn):
        print(json.dumps({
            "status": "missing_fn",
            "error_type": "MissingFunction",
            "error": f"Function {fn_name} not defined or not callable",
            "passed": 0,
            "total": len(tests),
        }))
        return
    passed = 0
    first_fail = None
    error_type = None
    error_msg = None
    for idx, t in enumerate(tests):
        args = decode_val(t["args"])
        expected = decode_val(t["expected"])
        try:
            actual = fn(*args)
        except Exception as exc:
            if first_fail is None:
                first_fail = idx
                error_type = type(exc).__name__
                error_msg = str(exc)[:200]
            continue
        if strict_eq(actual, expected):
            passed += 1
        elif first_fail is None:
            first_fail = idx
            error_type = "AssertionMismatch"
            error_msg = f"got {repr(actual)[:100]} != expected {repr(expected)[:100]}"
    print(json.dumps({
        "status": "ok" if passed == len(tests) else "test_fail",
        "passed": passed,
        "total": len(tests),
        "first_fail": first_fail,
        "error_type": error_type,
        "error": error_msg,
    }))

if __name__ == "__main__":
    main()
'''


def _is_strict_int(val: Any) -> bool:
    return isinstance(val, int) and not isinstance(val, bool)


def _strip_think(raw: str) -> tuple[str, bool]:
    """Return (cleaned_text, truncated_in_think)."""
    lower = raw.lower()
    open_idx = lower.rfind("<think>")
    if open_idx != -1:
        close_idx = lower.rfind("</think>")
        if close_idx == -1 or close_idx < open_idx:
            return raw, True
        return raw[close_idx + len("</think>"):].strip(), False
    close_idx = lower.rfind("</think>")
    if close_idx != -1:
        return raw[close_idx + len("</think>"):].strip(), False
    return raw.strip(), False


def _extract_json_obj(text: str) -> tuple[dict[str, Any] | None, str | None]:
    """Extract a single JSON object from raw text or markdown fence."""
    candidates: list[str] = []
    for m in JSON_FENCE_RE.finditer(text):
        candidates.append(m.group(1).strip())
    candidates.append(text.strip())
    # Fallback: span from first '{' to last '}'
    first = text.find("{")
    last = text.rfind("}")
    if first != -1 and last != -1 and last > first:
        candidates.append(text[first: last + 1].strip())

    for cand in candidates:
        if not cand:
            continue
        try:
            obj = json.loads(cand)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            return obj, None
    return None, "Could not parse JSON object"


def _extract_python_code(text: str, fn_name: str) -> str:
    """Extract Python code block containing def fn_name, handling raw/fenced outputs."""
    fenced_blocks = [m.group(1).strip() for m in CODE_FENCE_RE.finditer(text)]
    if fenced_blocks:
        for block in fenced_blocks:
            if re.search(rf"^\s*def\s+{re.escape(fn_name)}\s*\(", block, re.MULTILINE):
                return block
        return fenced_blocks[0]

    # Handle completion prompts that ended with opening ```python\n so model closes with ```
    if "```" in text:
        before_fence = text.split("```", 1)[0].strip()
        if f"def {fn_name}" in before_fence:
            return before_fence

    return text.strip()


def _check_ast_safety(tree: ast.AST) -> str | None:
    """Return error description if AST contains forbidden imports/calls/dunder attrs."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".", 1)[0]
                if root in FORBIDDEN_MODULES or root not in SAFE_IMPORT_MODULES:
                    return f"Forbidden import: {alias.name}"
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            root = mod.split(".", 1)[0]
            if node.level > 0 or root in FORBIDDEN_MODULES or root not in SAFE_IMPORT_MODULES:
                return f"Forbidden import-from: {mod}"
        elif isinstance(node, ast.Name):
            if node.id in FORBIDDEN_NAMES:
                return f"Forbidden identifier: {node.id}"
        elif isinstance(node, ast.Attribute):
            if node.attr.startswith("__") and node.attr.endswith("__"):
                return f"Forbidden dunder attribute: {node.attr}"
            if node.attr in FORBIDDEN_NAMES:
                return f"Forbidden attribute: {node.attr}"
    return None


def _score_json_transform(
    item: dict[str, Any],
    text: str,
    finish_reason: str | None,
) -> dict[str, Any]:
    exp = item["oracle_spec"]["expected"]
    obj, err = _extract_json_obj(text)
    if obj is None:
        outcome = "TRUNCATED_OUTPUT" if finish_reason == "length" else "PARSE_OR_SYNTAX_ERROR"
        return {
            "outcome": outcome,
            "error": err,
            "fields": {
                "ids_0_exact": False,
                "ids_exact": False,
                "count_exact": False,
                "sum_exact": False,
                "max_id_exact": False,
            },
        }

    expected_keys = {"ids", "count", "sum", "max_id"}
    if set(obj.keys()) != expected_keys:
        outcome = "TRUNCATED_OUTPUT" if finish_reason == "length" else "PARSE_OR_SYNTAX_ERROR"
        return {
            "outcome": outcome,
            "error": f"Schema mismatch: got keys {sorted(obj.keys())}",
            "fields": {
                "ids_0_exact": False,
                "ids_exact": False,
                "count_exact": False,
                "sum_exact": False,
                "max_id_exact": False,
            },
        }

    ids_val = obj["ids"]
    count_val = obj["count"]
    sum_val = obj["sum"]
    max_id_val = obj["max_id"]

    ids_is_list_str = isinstance(ids_val, list) and all(isinstance(x, str) for x in ids_val)
    ids_0_exact = bool(ids_is_list_str and len(ids_val) >= 1 and ids_val[0] == exp["ids"][0])
    ids_exact = bool(ids_is_list_str and ids_val == exp["ids"])
    count_exact = bool(_is_strict_int(count_val) and count_val == exp["count"])
    sum_exact = bool(_is_strict_int(sum_val) and sum_val == exp["sum"])
    max_id_exact = bool(isinstance(max_id_val, str) and max_id_val == exp["max_id"])

    all_ok = ids_exact and count_exact and sum_exact and max_id_exact
    if all_ok:
        outcome = "PASS"
        error = None
    elif finish_reason == "length":
        outcome = "TRUNCATED_OUTPUT"
        error = "Truncated before completing valid answer"
    else:
        outcome = "WRONG_VALUE"
        mismatches = [
            k for k, ok in [
                ("ids", ids_exact),
                ("count", count_exact),
                ("sum", sum_exact),
                ("max_id", max_id_exact),
            ]
            if not ok
        ]
        error = f"Mismatch in fields: {', '.join(mismatches)}"

    return {
        "outcome": outcome,
        "error": error,
        "fields": {
            "ids_0_exact": ids_0_exact,
            "ids_exact": ids_exact,
            "count_exact": count_exact,
            "sum_exact": sum_exact,
            "max_id_exact": max_id_exact,
        },
    }


def _score_graph_path(
    item: dict[str, Any],
    text: str,
    finish_reason: str | None,
) -> dict[str, Any]:
    spec = item["oracle_spec"]
    start = spec["start"]
    edge_set = {(u, v) for u, v in spec["edges"]}
    sink_set = set(spec["sinks"])
    node_tags = spec["node_tags"]
    exp_path = spec["expected_path"]
    exp_hops = spec["expected_hops"]
    exp_tag = spec["expected_terminal_tag"]

    obj, err = _extract_json_obj(text)
    if obj is None:
        outcome = "TRUNCATED_OUTPUT" if finish_reason == "length" else "PARSE_OR_SYNTAX_ERROR"
        return {
            "outcome": outcome,
            "error": err,
            "prefix_valid_hops": 0,
            "expected_hops": exp_hops,
            "fields": {
                "start_exact": False,
                "first_hop_exact": False,
                "path_exact": False,
                "hops_exact": False,
                "terminal_tag_exact": False,
            },
        }

    expected_keys = {"path", "hops", "terminal_tag"}
    if set(obj.keys()) != expected_keys:
        outcome = "TRUNCATED_OUTPUT" if finish_reason == "length" else "PARSE_OR_SYNTAX_ERROR"
        return {
            "outcome": outcome,
            "error": f"Schema mismatch: got keys {sorted(obj.keys())}",
            "prefix_valid_hops": 0,
            "expected_hops": exp_hops,
            "fields": {
                "start_exact": False,
                "first_hop_exact": False,
                "path_exact": False,
                "hops_exact": False,
                "terminal_tag_exact": False,
            },
        }

    path_val = obj["path"]
    hops_val = obj["hops"]
    tag_val = obj["terminal_tag"]

    valid_path_list = isinstance(path_val, list) and len(path_val) >= 1 and all(isinstance(n, str) for n in path_val)
    start_exact = bool(valid_path_list and path_val[0] == start)

    prefix_valid_hops = 0
    all_edges_legal = False
    if start_exact:
        all_edges_legal = True
        for i in range(len(path_val) - 1):
            if (path_val[i], path_val[i + 1]) in edge_set:
                prefix_valid_hops += 1
            else:
                all_edges_legal = False
                break

    ends_at_sink = bool(valid_path_list and path_val[-1] in sink_set)
    trajectory_valid = bool(start_exact and all_edges_legal and ends_at_sink)
    path_exact = bool(valid_path_list and path_val == exp_path)
    hops_exact = bool(
        _is_strict_int(hops_val)
        and valid_path_list
        and hops_val == len(path_val) - 1
        and hops_val == exp_hops
    )
    tag_exact = bool(
        _is_strict_int(tag_val)
        and valid_path_list
        and path_val[-1] in node_tags
        and tag_val == node_tags[path_val[-1]]
        and tag_val == exp_tag
    )

    if trajectory_valid and path_exact and hops_exact and tag_exact:
        outcome = "PASS"
        error = None
    elif finish_reason == "length":
        outcome = "TRUNCATED_OUTPUT"
        error = "Truncated before completing valid trajectory"
    elif not trajectory_valid:
        outcome = "INVALID_TRAJECTORY"
        if not start_exact:
            error = f"Path does not start at {start}"
        elif not all_edges_legal:
            error = f"Illegal edge after {prefix_valid_hops} valid hops"
        else:
            error = f"Path ends at non-sink node {path_val[-1]}"
    else:
        outcome = "WRONG_VALUE"
        mismatches = []
        if not hops_exact:
            mismatches.append("hops")
        if not tag_exact:
            mismatches.append("terminal_tag")
        if not path_exact:
            mismatches.append("path")
        error = f"Mismatch in fields: {', '.join(mismatches)}"

    return {
        "outcome": outcome,
        "error": error,
        "prefix_valid_hops": prefix_valid_hops,
        "expected_hops": exp_hops,
        "fields": {
            "start_exact": start_exact,
            "first_hop_exact": prefix_valid_hops >= 1,
            "path_exact": path_exact,
            "hops_exact": hops_exact,
            "terminal_tag_exact": tag_exact,
        },
    }


def _score_code_patch(
    item: dict[str, Any],
    text: str,
    finish_reason: str | None,
) -> dict[str, Any]:
    spec = item["oracle_spec"]
    fn_name = spec["fn_name"]
    tests = spec["tests"]
    total = len(tests)

    code = _extract_python_code(text, fn_name)
    if not code:
        outcome = "TRUNCATED_OUTPUT" if finish_reason == "length" else "PARSE_OR_SYNTAX_ERROR"
        return {
            "outcome": outcome,
            "error": "Empty code response",
            "parsed": False,
            "passed_tests": 0,
            "total_tests": total,
        }

    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        outcome = "TRUNCATED_OUTPUT" if finish_reason == "length" else "PARSE_OR_SYNTAX_ERROR"
        return {
            "outcome": outcome,
            "error": f"SyntaxError: {exc.msg}",
            "parsed": False,
            "passed_tests": 0,
            "total_tests": total,
        }

    safety_err = _check_ast_safety(tree)
    if safety_err is not None:
        return {
            "outcome": "UNSAFE_CODE",
            "error": safety_err,
            "parsed": True,
            "passed_tests": 0,
            "total_tests": total,
        }

    has_fn = any(
        isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == fn_name
        for n in ast.walk(tree)
    )
    if not has_fn:
        outcome = "TRUNCATED_OUTPUT" if finish_reason == "length" else "PARSE_OR_SYNTAX_ERROR"
        return {
            "outcome": outcome,
            "error": f"Missing function definition `def {fn_name}(...)`",
            "parsed": True,
            "passed_tests": 0,
            "total_tests": total,
        }

    payload = json.dumps({"code": code, "fn_name": fn_name, "tests": tests})
    min_env = {
        "PATH": "",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONNOUSERSITE": "1",
    }
    with tempfile.TemporaryDirectory(prefix="mt_probe_sandbox_") as tmpdir:
        runner_path = Path(tmpdir) / "runner.py"
        runner_path.write_text(_RUNNER_TEMPLATE, encoding="utf-8")
        try:
            proc = subprocess.run(
                [sys.executable, "-I", "-B", str(runner_path)],
                input=payload,
                text=True,
                capture_output=True,
                cwd=tmpdir,
                env=min_env,
                timeout=SANDBOX_TIMEOUT_SEC,
            )
        except subprocess.TimeoutExpired:
            return {
                "outcome": "TIMEOUT",
                "error": f"Execution exceeded {SANDBOX_TIMEOUT_SEC}s",
                "parsed": True,
                "passed_tests": 0,
                "total_tests": total,
            }

    if proc.returncode != 0:
        return {
            "outcome": "TEST_FAIL",
            "error": f"Subprocess exited with code {proc.returncode}: {proc.stderr.strip()[:200]}",
            "parsed": True,
            "passed_tests": 0,
            "total_tests": total,
        }

    try:
        res = json.loads(proc.stdout.strip().splitlines()[-1])
    except Exception:
        return {
            "outcome": "TEST_FAIL",
            "error": f"Malformed sandbox output: {proc.stdout[:200]}",
            "parsed": True,
            "passed_tests": 0,
            "total_tests": total,
        }

    passed = int(res.get("passed", 0))
    status = res.get("status")
    if status == "ok" and passed == total:
        return {
            "outcome": "PASS",
            "error": None,
            "parsed": True,
            "passed_tests": passed,
            "total_tests": total,
        }
    if finish_reason == "length":
        outcome = "TRUNCATED_OUTPUT"
    else:
        outcome = "TEST_FAIL"
    return {
        "outcome": outcome,
        "error": res.get("error") or res.get("error_type") or f"{passed}/{total} passed",
        "parsed": True,
        "passed_tests": passed,
        "total_tests": total,
    }


def score_single(
    item: dict[str, Any],
    response_text: str,
    finish_reason: str | None = None,
) -> dict[str, Any]:
    """Score one prediction against one dataset item."""
    if not isinstance(response_text, str):
        return {
            "case_id": item["case_id"],
            "world_id": item["world_id"],
            "domain": item["domain"],
            "variant": item["variant"],
            "outcome": "PARSE_OR_SYNTAX_ERROR",
            "passed": False,
            "error": "Non-string response",
        }

    cleaned, truncated_in_think = _strip_think(response_text)
    if truncated_in_think:
        return {
            "case_id": item["case_id"],
            "world_id": item["world_id"],
            "domain": item["domain"],
            "variant": item["variant"],
            "outcome": "TRUNCATED_IN_THINK",
            "passed": False,
            "error": "Unclosed <think> block",
        }

    domain = item["domain"]
    if domain == "json_transform":
        detail = _score_json_transform(item, cleaned, finish_reason)
    elif domain == "graph_path":
        detail = _score_graph_path(item, cleaned, finish_reason)
    elif domain == "code_patch":
        detail = _score_code_patch(item, cleaned, finish_reason)
    else:
        raise ValueError(f"Unknown domain: {domain}")

    result = {
        "case_id": item["case_id"],
        "world_id": item["world_id"],
        "domain": domain,
        "variant": item["variant"],
        "passed": detail["outcome"] == "PASS",
    }
    result.update(detail)
    return result


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def _extract_pred_record(rec: dict[str, Any]) -> tuple[str, str | None]:
    for key in ("response", "prediction", "output", "text", "completion"):
        if key in rec:
            return rec[key], rec.get("finish_reason")
    raise KeyError(f"Prediction record for {rec.get('case_id')} missing text field")


def score_dataset(
    dataset_rows: list[dict[str, Any]],
    pred_map: dict[str, tuple[str, str | None]],
) -> dict[str, Any]:
    """Score an entire dataset and aggregate domain/overall diagnostics."""
    per_case: list[dict[str, Any]] = []
    by_domain: dict[str, list[dict[str, Any]]] = defaultdict(list)
    worlds: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for item in dataset_rows:
        cid = item["case_id"]
        if cid not in pred_map:
            res = {
                "case_id": cid,
                "world_id": item["world_id"],
                "domain": item["domain"],
                "variant": item["variant"],
                "outcome": "PARSE_OR_SYNTAX_ERROR",
                "passed": False,
                "error": "Missing prediction",
            }
        else:
            resp, fin = pred_map[cid]
            res = score_single(item, resp, fin)
        per_case.append(res)
        by_domain[item["domain"]].append(res)
        worlds[item["world_id"]].append(res)

    domain_summary: dict[str, Any] = {}
    for domain in sorted(by_domain.keys()):
        rows = by_domain[domain]
        n_cases = len(rows)
        n_pass = sum(1 for r in rows if r["passed"])
        outcomes = Counter(r["outcome"] for r in rows)

        dom_worlds: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for r in rows:
            dom_worlds[r["world_id"]].append(r)
        n_worlds = len(dom_worlds)
        both_ok = sum(1 for ws in dom_worlds.values() if len(ws) == 2 and all(x["passed"] for x in ws))

        entry: dict[str, Any] = {
            "n_cases": n_cases,
            "pass_count": n_pass,
            "task_success": n_pass / n_cases if n_cases else 0.0,
            "n_worlds": n_worlds,
            "both_correct_count": both_ok,
            "world_both_correct": both_ok / n_worlds if n_worlds else 0.0,
            "outcome_counts": dict(outcomes),
        }

        if domain == "json_transform":
            f_keys = ["ids_0_exact", "ids_exact", "count_exact", "sum_exact", "max_id_exact"]
            diag = {}
            for fk in f_keys:
                diag[fk] = sum(1 for r in rows if r.get("fields", {}).get(fk, False)) / n_cases
            diag["early_minus_late_ids0_minus_maxid"] = diag["ids_0_exact"] - diag["max_id_exact"]
            entry["diagnostics"] = diag
        elif domain == "graph_path":
            f_keys = ["start_exact", "first_hop_exact", "path_exact", "hops_exact", "terminal_tag_exact"]
            diag = {}
            for fk in f_keys:
                diag[fk] = sum(1 for r in rows if r.get("fields", {}).get(fk, False)) / n_cases
            diag["mean_prefix_valid_hops"] = (
                sum(float(r.get("prefix_valid_hops", 0)) for r in rows) / n_cases
            )
            diag["mean_expected_hops"] = (
                sum(float(r.get("expected_hops", 0)) for r in rows if "expected_hops" in r)
                / max(1, sum(1 for r in rows if "expected_hops" in r))
            )
            entry["diagnostics"] = diag
        elif domain == "code_patch":
            parsed_cnt = sum(1 for r in rows if r.get("parsed", False))
            test_rates = [
                (r.get("passed_tests", 0) / r["total_tests"]) if r.get("total_tests", 0) > 0 else 0.0
                for r in rows
            ]
            entry["diagnostics"] = {
                "extract_parse_acc": parsed_cnt / n_cases,
                "mean_test_pass_rate": sum(test_rates) / n_cases,
                "full_pass_acc": n_pass / n_cases,
            }

        domain_summary[domain] = entry

    total_cases = len(per_case)
    total_pass = sum(1 for r in per_case if r["passed"])
    total_worlds = len(worlds)
    world_both_count = sum(
        1 for ws in worlds.values() if len(ws) == 2 and all(x["passed"] for x in ws)
    )
    overall_outcomes = Counter(r["outcome"] for r in per_case)
    macro_ts = sum(d["task_success"] for d in domain_summary.values()) / len(domain_summary)
    macro_bc = sum(d["world_both_correct"] for d in domain_summary.values()) / len(domain_summary)

    return {
        "n_cases": total_cases,
        "pass_count": total_pass,
        "micro_task_success": total_pass / total_cases if total_cases else 0.0,
        "macro_task_success": macro_ts,
        "n_worlds": total_worlds,
        "world_both_correct_count": world_both_count,
        "world_both_correct": world_both_count / total_worlds if total_worlds else 0.0,
        "macro_world_both_correct": macro_bc,
        "outcome_counts": dict(overall_outcomes),
        "domains": domain_summary,
        "per_case": per_case,
    }


def _percentile(sorted_vals: list[float], q: float) -> float:
    """Linear-interpolated percentile for q in [0, 1]."""
    if not sorted_vals:
        return 0.0
    pos = (len(sorted_vals) - 1) * q
    lo = math.floor(pos)
    hi = math.ceil(pos)
    if lo == hi:
        return sorted_vals[lo]
    frac = pos - lo
    return sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac


def exact_mcnemar_p(repaired: int, broken: int) -> float:
    """Exact two-sided binomial test p-value for paired discordant counts."""
    n = repaired + broken
    if n == 0:
        return 1.0
    k = min(repaired, broken)
    # Use exact integer numerator / 2^n to avoid overflow even for large n
    numer = sum(math.comb(n, i) for i in range(k + 1))
    # Exact scaling via bit_length when n > 1000
    if n <= 1000:
        p = 2.0 * numer / float(1 << n)
    else:
        log_p = math.log(2.0) + math.log(numer) - n * math.log(2.0)
        p = math.exp(log_p)
    return min(1.0, p)


def stratified_world_bootstrap(
    cand_worlds: dict[str, dict[str, Any]],
    base_worlds: dict[str, dict[str, Any]],
    n_resamples: int = 10000,
    seed: int = 4090,
) -> dict[str, Any]:
    """World-clustered stratified paired bootstrap (candidate minus baseline)."""
    domains = sorted({w["domain"] for w in cand_worlds.values()})
    by_dom: dict[str, list[str]] = {
        d: sorted(wid for wid, w in cand_worlds.items() if w["domain"] == d)
        for d in domains
    }
    rng = random.Random(seed)

    # Precompute per-world pass sums (0, 1, or 2) and both_correct (0 or 1)
    world_delta_cases: dict[str, int] = {}
    world_delta_both: dict[str, int] = {}
    for wid in cand_worlds:
        c = cand_worlds[wid]
        b = base_worlds[wid]
        world_delta_cases[wid] = c["n_pass"] - b["n_pass"]
        world_delta_both[wid] = int(c["both"]) - int(b["both"])

    macro_ts_deltas: list[float] = []
    micro_ts_deltas: list[float] = []
    both_deltas: list[float] = []
    dom_ts_deltas: dict[str, list[float]] = {d: [] for d in domains}

    total_worlds = sum(len(v) for v in by_dom.values())
    total_cases = total_worlds * 2

    for _ in range(n_resamples):
        sum_dom_ts = 0.0
        sum_cases_delta = 0
        sum_both_delta = 0
        for d in domains:
            wlist = by_dom[d]
            m = len(wlist)
            d_case_delta = 0
            for _j in range(m):
                wid = wlist[rng.randrange(m)]
                d_case_delta += world_delta_cases[wid]
                sum_both_delta += world_delta_both[wid]
            d_ts = d_case_delta / (2.0 * m)
            dom_ts_deltas[d].append(d_ts)
            sum_dom_ts += d_ts
            sum_cases_delta += d_case_delta
        macro_ts_deltas.append(sum_dom_ts / len(domains))
        micro_ts_deltas.append(sum_cases_delta / total_cases)
        both_deltas.append(sum_both_delta / total_worlds)

    macro_ts_deltas.sort()
    micro_ts_deltas.sort()
    both_deltas.sort()

    def _ci_block(sorted_samples: list[float], observed: float) -> dict[str, float]:
        return {
            "delta": observed,
            "ci95_low": _percentile(sorted_samples, 0.025),
            "ci95_high": _percentile(sorted_samples, 0.975),
        }

    obs_dom_ts = {
        d: sum(world_delta_cases[wid] for wid in by_dom[d]) / (2.0 * len(by_dom[d]))
        for d in domains
    }
    obs_macro_ts = sum(obs_dom_ts.values()) / len(domains)
    obs_micro_ts = sum(world_delta_cases.values()) / total_cases
    obs_both = sum(world_delta_both.values()) / total_worlds

    per_domain_ci = {}
    for d in domains:
        s = sorted(dom_ts_deltas[d])
        per_domain_ci[d] = _ci_block(s, obs_dom_ts[d])

    return {
        "n_resamples": n_resamples,
        "seed": seed,
        "macro_task_success": _ci_block(macro_ts_deltas, obs_macro_ts),
        "micro_task_success": _ci_block(micro_ts_deltas, obs_micro_ts),
        "world_both_correct": _ci_block(both_deltas, obs_both),
        "per_domain_task_success": per_domain_ci,
    }


def _index_worlds(report: dict[str, Any]) -> dict[str, dict[str, Any]]:
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in report["per_case"]:
        grouped[row["world_id"]].append(row)
    out: dict[str, dict[str, Any]] = {}
    for wid, rows in grouped.items():
        out[wid] = {
            "domain": rows[0]["domain"],
            "n_pass": sum(1 for r in rows if r["passed"]),
            "both": len(rows) == 2 and all(r["passed"] for r in rows),
        }
    return out


def compare_runs(
    cand_report: dict[str, Any],
    base_report: dict[str, Any],
    n_resamples: int = 10000,
    seed: int = 4090,
) -> dict[str, Any]:
    cand_w = _index_worlds(cand_report)
    base_w = _index_worlds(base_report)
    if set(cand_w.keys()) != set(base_w.keys()):
        raise ValueError("Candidate and baseline world sets do not match")

    both_pass = 0
    repaired = 0
    broken = 0
    both_fail = 0
    for wid in sorted(cand_w.keys()):
        c = cand_w[wid]["both"]
        b = base_w[wid]["both"]
        if c and b:
            both_pass += 1
        elif c and not b:
            repaired += 1
        elif not c and b:
            broken += 1
        else:
            both_fail += 1

    mcnemar_p = exact_mcnemar_p(repaired, broken)
    boot = stratified_world_bootstrap(cand_w, base_w, n_resamples=n_resamples, seed=seed)

    mts = boot["macro_task_success"]
    wbc = boot["world_both_correct"]
    gates = {
        "macro_task_success": {
            "H1_superiority": bool(mts["ci95_low"] > 0.0 and mts["delta"] >= 0.03),
            "H3_r3_non_inferiority": bool(mts["ci95_low"] > -0.03),
        },
        "world_both_correct": {
            "H1_superiority": bool(wbc["ci95_low"] > 0.0 and wbc["delta"] >= 0.03),
            "H3_r3_non_inferiority": bool(wbc["ci95_low"] > -0.03),
        },
    }

    return {
        "world_both_correct_contingency": {
            "both_pass": both_pass,
            "repaired": repaired,
            "broken": broken,
            "both_fail": both_fail,
            "exact_mcnemar_p_two_sided": mcnemar_p,
        },
        "bootstrap": boot,
        "gates": gates,
    }


def _load_pred_map(path: Path) -> dict[str, tuple[str, str | None]]:
    out: dict[str, tuple[str, str | None]] = {}
    for rec in load_jsonl(path):
        cid = rec["case_id"]
        out[cid] = _extract_pred_record(rec)
    return out


def _print_summary(report: dict[str, Any], comparison: dict[str, Any] | None) -> None:
    print(
        f"Overall: task_success(macro)={report['macro_task_success']:.4f} "
        f"(micro={report['micro_task_success']:.4f}, {report['pass_count']}/{report['n_cases']}) | "
        f"world_both_correct={report['world_both_correct']:.4f} "
        f"({report['world_both_correct_count']}/{report['n_worlds']})"
    )
    for dom, d in report["domains"].items():
        print(
            f"  [{dom}] task_success={d['task_success']:.4f} ({d['pass_count']}/{d['n_cases']}) | "
            f"both_correct={d['world_both_correct']:.4f} ({d['both_correct_count']}/{d['n_worlds']}) | "
            f"outcomes={d['outcome_counts']}"
        )
    if comparison is not None:
        c = comparison["world_both_correct_contingency"]
        mts = comparison["bootstrap"]["macro_task_success"]
        wbc = comparison["bootstrap"]["world_both_correct"]
        print(
            f"Paired vs baseline: macro_TS delta={mts['delta']:+.4f} "
            f"95%CI=[{mts['ci95_low']:+.4f}, {mts['ci95_high']:+.4f}] | "
            f"both_correct delta={wbc['delta']:+.4f} "
            f"95%CI=[{wbc['ci95_low']:+.4f}, {wbc['ci95_high']:+.4f}]"
        )
        print(
            f"  McNemar(both_correct): repaired={c['repaired']}, broken={c['broken']}, "
            f"both_pass={c['both_pass']}, both_fail={c['both_fail']}, "
            f"p_exact_2s={c['exact_mcnemar_p_two_sided']:.6g}"
        )
        print(f"  Gates: {json.dumps(comparison['gates'])}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Score mt_probe_v1 predictions.")
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--predictions", type=Path, required=True)
    parser.add_argument("--baseline", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--bootstrap-resamples", type=int, default=10000)
    parser.add_argument("--seed", type=int, default=4090)
    args = parser.parse_args()

    dataset = load_jsonl(args.dataset)
    cand_report = score_dataset(dataset, _load_pred_map(args.predictions))

    payload: dict[str, Any] = {"candidate": cand_report}
    comparison = None
    if args.baseline is not None:
        base_report = score_dataset(dataset, _load_pred_map(args.baseline))
        comparison = compare_runs(
            cand_report,
            base_report,
            n_resamples=args.bootstrap_resamples,
            seed=args.seed,
        )
        payload["baseline"] = base_report
        payload["comparison"] = comparison

    if args.out is not None:
        args.out.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    _print_summary(cand_report, comparison)


if __name__ == "__main__":
    main()

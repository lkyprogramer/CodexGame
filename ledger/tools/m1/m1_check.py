#!/usr/bin/env python3
"""Gate before any equal-budget comparison: every result must be a complete, finite run.

  m1_check.py RESULT.json...     exit 0 only if all are status "ok", made every planned update, processed
  exactly the planned tokens and share one token budget. Files that are missing or were written
  before these fields existed (no "status") are rejected, not guessed.
"""
import json, math, sys


def problems(path):
    try:
        with open(path) as f:
            d = json.load(f)
    except (OSError, ValueError) as e:
        return ["unreadable: %s" % e], None
    if d.get("status") != "ok":
        return ["status %r: %s" % (d.get("status"), d.get("error"))], None
    p, a = [], d["args"]
    if d["updates"] != a["steps"]:
        p.append("%d of %d updates" % (d["updates"], a["steps"]))
    if not d["processed_tokens"] == d["planned_tokens"] > 0:
        p.append("processed %s of %s planned tokens" % (d["processed_tokens"], d["planned_tokens"]))
    if not d["train_seconds"] > 0:
        p.append("no training time")
    if not d["evals"] or d["evals"][-1]["step"] != a["steps"]:
        p.append("no evaluation after the last update")
    num = [v["ce"] for e in d["evals"] for v in e["by_k"].values()] + [x for r in d["log"] for x in r]
    if not all(isinstance(x, (int, float)) and math.isfinite(x) for x in num):
        p.append("non-finite values")
    return p, d["planned_tokens"]


def main(paths):
    bad, budgets = 0, set()
    for f in paths:
        p, b = problems(f)
        budgets.add(b)
        bad += bool(p)
        print("REJECT" if p else "OK", f, "; ".join(p))
    if not bad and len(budgets) > 1:
        print("REJECT different token budgets:", sorted(budgets)); bad = 1
    return 1 if bad or not paths else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

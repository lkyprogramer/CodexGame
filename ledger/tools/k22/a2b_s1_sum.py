#!/usr/bin/env python3
"""K22-A step 2b step 1 verdict (k22a2b_s1_contract.json) from an a2b_s1.sh run directory. Two parts, both rules unchanged:
  1. n3l_s1_sum.py on the run directory (identity of the default and of the f16 manifest under ASTRAL_ATTN_PV=f8, selftest
     117 / 117 with 2 f16acc cases as on 4a2d128, t45_sha, tokens equal across rounds, timing KEEP / NO_BENEFIT) without
     its single-window KL check;
  2. a2_s1b_sum.py on kl1b/ (2a step 1b's windows and gates; its "kv8h" is the f8 P V arm, its "kv8" main's kernel).
INVALID if either part is INVALID; FAIL if either part fails; else part 1's KEEP or NO_BENEFIT.
usage: a2b_s1_sum.py RUN_DIR. Exit 0 for KEEP / NO_BENEFIT, 1 otherwise."""
import contextlib
import importlib.util
import io
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
LABEL = "K22-A step 2b step 1"


def load(name):
    spec = importlib.util.spec_from_file_location(name, HERE / (name + ".py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def run(f, arg):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        f(arg)
    lines = buf.getvalue().strip().splitlines()
    return lines, (lines[-1].split()[-1] if lines else "INVALID")


def verdict(o):
    o = Path(o)
    N = load("n3l_s1_sum")
    N.LABEL = LABEL + " part 1"
    N.SELFTEST, N.F16ACC_CASES = "117 / 117 cases passed", 2
    N.KL_LENGTHS = ()
    K = load("a2_s1b_sum")
    K.LABEL = LABEL + " part 2 (KL, 2a step 1b windows) verdict: "
    l1, v1 = run(N.verdict, o)
    l2, v2 = run(K.verdict, o / "kl1b")
    if "INVALID" in (v1, v2):
        v = "INVALID"
    elif "FAIL" in (v1, v2):
        v = "FAIL"
    else:
        v = v1
    print("\n".join(l1 + l2 + [f"{LABEL} verdict: {v}"]))
    return 0 if v in ("KEEP", "NO_BENEFIT") else 1


if __name__ == "__main__":
    sys.exit(verdict(sys.argv[1]))

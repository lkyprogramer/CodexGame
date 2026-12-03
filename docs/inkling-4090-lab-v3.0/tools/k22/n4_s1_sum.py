#!/usr/bin/env python3
"""K22-N4 step 1 verdict (k22n4_contract.json) from an n4_s1.sh run directory: n3l_s1_sum.py's rules unchanged, applied to the
kv8qk mode (its h arm and its kv8h KL pair are ASTRAL_ATTN_F16ACC=kv8qk; its kv8 reference is K22-N3L's default kernel).
usage: n4_s1_sum.py RUN_DIR. Exit 0 for KEEP / NO_BENEFIT, 1 otherwise."""
import importlib.util
import sys
from pathlib import Path

spec = importlib.util.spec_from_file_location("n3l_s1_sum", Path(__file__).resolve().parent / "n3l_s1_sum.py")
N = importlib.util.module_from_spec(spec)
spec.loader.exec_module(N)
N.LABEL = "K22-N4 step 1"
verdict = N.verdict

if __name__ == "__main__":
    sys.exit(verdict(sys.argv[1]))

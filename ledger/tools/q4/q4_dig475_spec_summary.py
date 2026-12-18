#!/usr/bin/env python3
"""v3.0.475: one line per qwen4-spec JSON (plain ms/step, speculative ms/token, rounds). Usage: <dir> [glob without .json]"""
import json, sys, glob, os
pat = sys.argv[2] if len(sys.argv) > 2 else "E_*"
for f in sorted(glob.glob(sys.argv[1] + "/" + pat + ".json")):
    d = json.load(open(f))
    if "plain" not in d: continue
    p = d["plain"]; s = d.get("spec") or {}
    print("%-14s plain %.4f ms/step | spec %.4f ms/token (%d rounds, %.2f tok/round) | %s" % (os.path.basename(f)[:-5], p["decode_ms"] / p["steps"], s["decode_ms"] / len(s["tokens"]), len(s["rounds"]), len(s["tokens"]) / len(s["rounds"]), d.get("dense", "")[-24:]))

#!/usr/bin/env python3
"""Kernels of two builds, instruction by instruction. usage: sass_cmp.py <base>.cubin <new>.cubin (cuobjdump from PATH)"""
import re, subprocess, sys
def load(p):
    out, name = {}, None
    for l in subprocess.run(["cuobjdump", "-sass", p], capture_output=True, text=True, check=True).stdout.splitlines():
        m = re.match(r"\s*Function : (\S+)", l)
        if m: name = m[1]; out[name] = []; continue
        m = re.match(r"\s*/\*[0-9a-f]{4,}\*/\s+(.*?);", l)
        if m and name: out[name].append(m[1])
    return out
a, b = load(sys.argv[1]), load(sys.argv[2])
same = [k for k in a if k in b and a[k] == b[k]]
print("kernels", len(a), len(b), "same code", len(same), "gone", sorted(a.keys() - b.keys()), "new", sorted(b.keys() - a.keys()))
op = lambda s: re.sub(r"^@!?U?P\w+\s+", "", s).split()[0]
for k in sorted(a.keys() & b.keys()):
    if a[k] == b[k]: continue
    ca, cb = {}, {}
    for s in a[k]: ca[op(s)] = ca.get(op(s), 0) + 1
    for s in b[k]: cb[op(s)] = cb.get(op(s), 0) + 1
    d = {o: cb.get(o, 0) - ca.get(o, 0) for o in sorted(ca.keys() | cb.keys()) if cb.get(o, 0) != ca.get(o, 0)}
    print(k, len(a[k]), "->", len(b[k]), "opcode counts:", d or "equal")

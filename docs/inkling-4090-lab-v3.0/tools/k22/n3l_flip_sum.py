#!/usr/bin/env python3
"""K22-N3L default switch check (k22n3l_contract.json "validation_route") from an n3l_flip.sh run directory.
PASS: pairs "default" (hold vs flip) and "optout" (base vs flip0) byte-identical in every f16 (4) and kv8 (3) file,
selftest 115 / 115 without f16acc GEMM cases, t45_sha exit 0. usage: n3l_flip_sum.py RUN_DIR. Exit 0 for PASS."""
import re
import sys
from pathlib import Path

WANT = {"f16": 4, "kv8": 3}
SELFTEST = "115 / 115 cases passed"


def verdict(o):
    o = Path(o)
    bad, lines, ident = [], [], {}
    text = (o / "ident.txt").read_text() if (o / "ident.txt").is_file() else ""
    for line in text.splitlines():
        m = re.match(r"ident (\w+) (\w+): (\d+) files, (\d+) differ", line)
        if m:
            ident[(m.group(1), m.group(2))] = (int(m.group(3)), int(m.group(4)))
        elif " rc=" in line and not line.endswith("rc=0"):
            bad.append("dump: " + line)
    for mode, n in WANT.items():
        for pair in ("default", "optout"):
            got = ident.get((mode, pair))
            if got is None or got[0] != n:
                bad.append(f"ident {mode} {pair}: {got}, want {n} files")
    checks = (o / "checks.txt").read_text() if (o / "checks.txt").is_file() else ""
    if "selftest rc=" not in checks or "t45 rc=" not in checks:
        bad.append("checks incomplete")
    if bad:
        print("\n".join(["INVALID: " + b for b in bad] + ["K22-N3L default switch verdict: INVALID"]))
        return 1
    st_ok = "selftest rc=0" in checks and SELFTEST in checks and "f16acc cases 0" in checks
    t45_ok = "t45 rc=0" in checks
    for (mode, pair), (n, d) in sorted(ident.items()):
        lines.append(f"ident {mode} {pair}: {n} files, {d} differ")
    lines.append(f"selftest {'ok' if st_ok else 'FAILED'}; t45_sha {'ok' if t45_ok else 'FAILED'}")
    ok = st_ok and t45_ok and all(d == 0 for _, d in ident.values())
    v = "PASS" if ok else "FAIL"
    lines.append(f"K22-N3L default switch verdict: {v}")
    print("\n".join(lines))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(verdict(sys.argv[1]))

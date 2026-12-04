#!/usr/bin/env python3
"""K22-A 2a default switch check (k22a2_s1b_contract.json "default_switch_v3_0_160") from an a2_flip.sh run directory.
PASS: pairs "default" (hold vs flip) and "optout" (base vs flip0) byte-identical in every f16 (4) and kv8 (3) file,
selftest 117 / 117 with 2 f16acc GEMM cases (as on 23b9c11), t45_sha exit 0. usage: a2_flip_sum.py RUN_DIR. Exit 0 for PASS."""
import re
import sys
from pathlib import Path

WANT = {"f16": 4, "kv8": 3}
SELFTEST = "117 / 117 cases passed"
F16ACC = "f16acc cases 2"
LABEL = "K22-A 2a default switch verdict: "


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
        print("\n".join(["INVALID: " + b for b in bad] + [LABEL + "INVALID"]))
        return 1
    st_ok = "selftest rc=0" in checks and SELFTEST in checks and F16ACC in checks
    t45_ok = "t45 rc=0" in checks
    for (mode, pair), (n, d) in sorted(ident.items()):
        lines.append(f"ident {mode} {pair}: {n} files, {d} differ")
    lines.append(f"selftest {'ok' if st_ok else 'FAILED'}; t45_sha {'ok' if t45_ok else 'FAILED'}")
    ok = st_ok and t45_ok and all(d == 0 for _, d in ident.values())
    v = "PASS" if ok else "FAIL"
    lines.append(LABEL + v)
    print("\n".join(lines))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(verdict(sys.argv[1]))

#!/usr/bin/env python3
"""K22-N2 step 1 verdict (k22n2_contract.json) from an n2_s1.sh run directory (lengths 2048 / 32768 / 130944, 5 rounds).
usage: n2_s1_sum.py RUN_DIR. Exit 0 for KEEP / NO_BENEFIT, 1 otherwise."""
import re
import statistics
import sys
from pathlib import Path

TIME = re.compile(r"^(\d+) (base|cand|h) (\d+) rc=(\d+) prompt (\d+) tok in ([0-9.]+) s tok=([0-9a-f]+)$")
IDENT = re.compile(r"^ident (f16|kv8) (default|h): (\d+) files, (\d+) differ$")
DUMP = re.compile(r"^(f16|kv8) (base|cand|cand_h) rc=(\d+)$")
HDIFF = re.compile(r"^hdiff (\S+): (\d+) floats, largest \|difference\| (\S+), argmax equal (True|False)$")
LENGTHS, ROUNDS, ARMS, PAIRS = (2048, 32768, 130944), 5, ("base", "cand", "h"), ("default", "h")
GAIN_MID, GAIN_LONG = 0.08, 0.05   # h against base at 32,768 and 130,944
SELFTEST, F16ACC_CASES = "114 / 114 cases passed", 2
LABEL = "K22-N2 step 1"


def lines_of(p):
    return p.read_text().splitlines() if p.is_file() else []


def pct(a, b):
    return f"{100 * (a / b - 1):+.2f}%"


def verdict(o):
    o = Path(o)
    bad, out, ident, hdiff = [], [], {}, []
    for line in lines_of(o / "ident.txt"):
        line = line.strip()
        m, d, h = IDENT.match(line), DUMP.match(line), HDIFF.match(line)
        if m:
            ident[(m.group(1), m.group(2))] = (int(m.group(3)), int(m.group(4)))
        elif d and d.group(3) != "0":
            bad.append("dump: " + line)
        elif h:
            hdiff.append((h.group(1), float(h.group(3)), h.group(4) == "True"))
    checks = lines_of(o / "checks.txt")
    st_ok = any(c.startswith("selftest rc=0 ") and c.endswith(SELFTEST) for c in checks) and f"f16acc cases {F16ACC_CASES}" in checks
    t45_ok = "t45 rc=0" in checks
    runs = {}
    for line in lines_of(o / "time.txt"):
        m = TIME.match(line.strip())
        if not m:
            bad.append("time line: " + line)
            continue
        _, arm, L, rc, n, s, tok = m.groups()
        if rc != "0" or n != L:
            bad.append("time run: " + line)
        runs.setdefault(int(L), {}).setdefault(arm, []).append((float(s), tok))
    want = {(md, p) for md in ("f16", "kv8") for p in PAIRS}
    if set(ident) != want or any(n == 0 for n, _ in ident.values()):
        bad.append(f"ident incomplete: {sorted(ident)}")
    if set(runs) != set(LENGTHS):
        bad.append(f"lengths {sorted(runs)}, want {list(LENGTHS)}")
    for L in LENGTHS:
        if any(len(runs.get(L, {}).get(a, [])) != ROUNDS for a in ARMS):
            bad.append(f"{L}: want {ROUNDS} runs per arm")
    if bad:
        print("\n".join(["INVALID: " + b for b in bad] + [f"{LABEL} verdict: INVALID"]))
        return 1
    out.append("ident: " + ", ".join(f"{md} {p} {n} files, {d} differ" for (md, p), (n, d) in sorted(ident.items())))
    if hdiff:
        out.append("f16acc vs default logits (informative): " + "; ".join(f"{n} max |d| {d:.3g} argmax {'same' if a else 'DIFFERENT'}" for n, d, a in hdiff))
    out.append(f"selftest {'ok' if st_ok else 'FAILED'}; t45_sha {'ok' if t45_ok else 'FAILED'}")
    tok_arm = all(len({t for _, t in runs[L][a]}) == 1 for L in LENGTHS for a in ARMS)
    tok_h = all({t for _, t in runs[L]["h"]} == {t for _, t in runs[L]["base"]} for L in LENGTHS)
    stats = {}
    for L in LENGTHS:
        med = {a: statistics.median(s for s, _ in runs[L][a]) for a in ARMS}
        spread = {a: max(s for s, _ in runs[L][a]) - min(s for s, _ in runs[L][a]) for a in ARMS}
        stats[L] = (med, spread)
        out.append(f"{L}: prefill base {med['base']:.3f} s, cand {med['cand']:.3f} s ({pct(med['cand'], med['base'])}), "
                   f"f16acc {med['h']:.3f} s ({pct(med['h'], med['base'])}); spread {max(spread.values()):.3f} s")
    out.append(f"tokens equal across rounds in every arm: {tok_arm}; f16acc tokens equal to base's (informative): {tok_h}")
    if ident[("f16", "default")][1] or ident[("kv8", "default")][1] or not st_ok or not t45_ok or not tok_arm:
        v = "FAIL"
    else:
        (sm, ss), (mm, ms_), (lm, ls) = (stats[L] for L in LENGTHS)
        sp = lambda s: max(s.values())   # noqa: E731
        keep = (sm["h"] <= sm["base"] + sp(ss)
                and mm["base"] - mm["h"] >= GAIN_MID * mm["base"]
                and lm["base"] - lm["h"] >= GAIN_LONG * lm["base"]
                and all(st[0]["cand"] <= st[0]["base"] + sp(st[1]) for st in stats.values()))
        v = "KEEP" if keep else "NO_BENEFIT"
    out.append(f"{LABEL} verdict: {v}")
    print("\n".join(out))
    return 0 if v in ("KEEP", "NO_BENEFIT") else 1


if __name__ == "__main__":
    sys.exit(verdict(sys.argv[1]))

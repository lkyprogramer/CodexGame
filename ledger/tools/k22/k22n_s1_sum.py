#!/usr/bin/env python3
"""K22-N1 step 1 verdict (k22n_s1_contract.json) from a k22n_s1.sh run directory (lengths 2048 / 32768 / 130944, 5 rounds).
usage: k22n_s1_sum.py RUN_DIR. Exit 0 for KEEP / NO_BENEFIT, 1 otherwise."""
import re
import statistics
import sys
from pathlib import Path

TIME = re.compile(r"^(\d+) (base|i8|i8m2) (\d+) rc=(\d+) prompt (\d+) tok in ([0-9.]+) s tok=([0-9a-f]+)$")
IDENT = re.compile(r"^ident (f16|kv8) (default|int8_mma2|int8_ref): (\d+) files, (\d+) differ$")
DUMP = re.compile(r"^(f16|kv8) (base|cand|ref_i8|cand_i8|cand_i8m2) rc=(\d+)$")
LENGTHS, ROUNDS, ARMS = (2048, 32768, 130944), 5, ("base", "i8", "i8m2")
PAIRS = ("default", "int8_mma2", "int8_ref")
GAIN_MID, GAIN_LONG = 0.08, 0.05   # int8 + mma4i against the default at 32,768 and 130,944
SELFTEST, MMA4I_CASES = "112 / 112 cases passed", 2
LABEL = "K22-N1 step 1"


def lines_of(p):
    return p.read_text().splitlines() if p.is_file() else []


def pct(a, b):
    return f"{100 * (a / b - 1):+.2f}%"


def verdict(o):
    o = Path(o)
    bad, out, ident = [], [], {}
    for line in lines_of(o / "ident.txt"):
        line = line.strip()
        m, d = IDENT.match(line), DUMP.match(line)
        if m:
            ident[(m.group(1), m.group(2))] = (int(m.group(3)), int(m.group(4)))
        elif d and d.group(3) != "0":
            bad.append("dump: " + line)
    checks = lines_of(o / "checks.txt")
    st_ok = any(c.startswith("selftest rc=0 ") and c.endswith(SELFTEST) for c in checks) and f"mma4i cases {MMA4I_CASES}" in checks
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
    differ = {p: sum(ident[(md, p)][1] for md in ("f16", "kv8")) for p in PAIRS}
    out.append("ident: " + ", ".join(f"{md} {p} {n} files, {d} differ" for (md, p), (n, d) in sorted(ident.items())))
    out.append(f"selftest {'ok' if st_ok else 'FAILED'}; t45_sha {'ok' if t45_ok else 'FAILED'}")
    tok_arm = all(len({t for _, t in runs[L][a]}) == 1 for L in LENGTHS for a in ARMS)
    tok_i8 = all({t for _, t in runs[L]["i8"]} == {t for _, t in runs[L]["i8m2"]} for L in LENGTHS)
    stats = {}
    for L in LENGTHS:
        med = {a: statistics.median(s for s, _ in runs[L][a]) for a in ARMS}
        spread = {a: max(s for s, _ in runs[L][a]) - min(s for s, _ in runs[L][a]) for a in ARMS}
        stats[L] = (med, spread)
        out.append(f"{L}: prefill base {med['base']:.3f} s, int8 mma4i {med['i8']:.3f} s ({pct(med['i8'], med['base'])}), "
                   f"int8 mma2 {med['i8m2']:.3f} s ({pct(med['i8m2'], med['base'])}); mma4i vs mma2 {pct(med['i8'], med['i8m2'])}; "
                   f"spread {max(spread.values()):.3f} s")
    out.append(f"tokens equal across rounds in every arm: {tok_arm}; int8 arms equal: {tok_i8}")
    out.append("step 0 numerics: " + ("the int8 logits equal REF's int8 arm byte for byte (step 0's G2 covers them)" if differ["int8_ref"] == 0
                                      else "the int8 logits differ from REF's int8 arm (G2 is judged on the candidate)"))
    if differ["default"] or differ["int8_mma2"] or not st_ok or not t45_ok or not tok_arm or not tok_i8:
        v = "FAIL"
    else:
        (sm, ss), (mm, _), (lm, _) = (stats[L] for L in LENGTHS)
        keep = (sm["i8"] <= sm["base"] + max(ss["base"], ss["i8"])
                and mm["base"] - mm["i8"] >= GAIN_MID * mm["base"]
                and lm["base"] - lm["i8"] >= GAIN_LONG * lm["base"])
        v = "KEEP" if keep else "NO_BENEFIT"
    out.append(f"{LABEL} verdict: {v}")
    print("\n".join(out))
    return 0 if v in ("KEEP", "NO_BENEFIT") else 1


if __name__ == "__main__":
    sys.exit(verdict(sys.argv[1]))

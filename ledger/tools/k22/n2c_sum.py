#!/usr/bin/env python3
"""K22-N2c verdict (k22n2c_contract.json) from an n2c_t20.sh run directory (n2b_sum.py's rules for one family, fp4h32).
usage: n2c_sum.py RUN_DIR. Exit 0 for GO / NO_GO, 1 for INVALID."""
import json
import re
import statistics
import sys
from pathlib import Path

ARMS, FAMILIES = ("off", "fp4", "fp4h32"), ("fp4h32",)
LENGTHS, ROUNDS, GAIN_MID = (32768, 130944), 3, 0.03   # fp4h32 must be at least 3% faster than off at 32,768
RC = re.compile(r"^(ref|dump (\S+)|num-3 (\S+)) rc=(\d+)$")
IDENT = re.compile(r"^ident (\S+) (main|ref|step): (\d+) files, (\d+) differ$")
TIME = re.compile(r"^(\d+) (off|fp4|fp4h32) (\d+) rc=(\d+) prompt (\d+) tok in ([0-9.]+) s tok=([0-9a-f]+)$")
WANT_IDENT = {("off", "main"), ("fp4", "ref"), ("fp4", "step"), ("fp4h32", "step")}
LABEL = "K22-N2c"


def lines_of(p):
    return p.read_text().splitlines() if p.is_file() else []


def verdict(o):
    o = Path(o)
    bad, out, rcs, ident, num3 = [], [], {}, {}, {}
    for line in lines_of(o / "num.txt"):
        line = line.strip()
        m, i = RC.match(line), IDENT.match(line)
        if m:
            rcs[m.group(1)] = m.group(4)
        elif i:
            ident[(i.group(1), i.group(2))] = (int(i.group(3)), int(i.group(4)))
    want_rc = ["ref"] + [f"dump {a}" for a in ARMS] + [f"num-3 {a}" for a in ARMS]
    for k in want_rc:
        # judge-paired exits 1 when num-3 fails; that is a result, not an invalid run
        if k not in rcs or (rcs[k] != "0" and not (k.startswith("num-3") and rcs[k] == "1")):
            bad.append(f"{k} rc={rcs.get(k)}")
    if set(ident) != WANT_IDENT or any(n == 0 for n, _ in ident.values()):
        bad.append(f"ident incomplete: {sorted(ident)}")
    elif any(d for _, d in ident.values()):
        bad.append("control differs: " + ", ".join(f"{a} {w} {d} of {n}" for (a, w), (n, d) in sorted(ident.items()) if d))
    for a in ARMS:
        p = o / a / "num3_b_prefill.json"
        try:
            j = json.loads(p.read_text())
            if j["complete"] is not True:
                bad.append(f"num-3 {a}: incomplete {j.get('problems')}")
                continue
            num3[a] = (bool(j["passed"]), j["checks"]["kl.max"]["ratio"], j["checks"]["kl.mean"]["ratio"], j["checks"]["argmax"]["flips"])
        except (OSError, ValueError, KeyError, TypeError):
            bad.append(f"num-3 {a}: unreadable")
            continue
        if (rcs.get(f"num-3 {a}") == "0") != num3[a][0]:
            bad.append(f"num-3 {a}: rc and passed disagree")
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
    for L in LENGTHS:
        if any(len(runs.get(L, {}).get(a, [])) != ROUNDS for a in ARMS):
            bad.append(f"{L}: want {ROUNDS} runs per arm")
    if bad:
        print("\n".join(["INVALID: " + b for b in bad] + [f"{LABEL} verdict: INVALID"]))
        return 1
    if num3["off"][0] is not True or num3["fp4"][0] is not False:
        print("INVALID: controls do not reproduce main's pass and K22-N2's failure\n" + f"{LABEL} verdict: INVALID")
        return 1
    out.append("controls: off = main, fp4 = K22-N2 byte for byte; step files equal across arms")
    med = {L: {a: statistics.median(s for s, _ in runs[L][a]) for a in ARMS} for L in LENGTHS}
    for a in ARMS:
        ok, kmax, kmean, flips = num3[a]
        gains = ", ".join(f"{L} {med[L][a]:.3f} s ({100 * (med[L][a] / med[L]['off'] - 1):+.2f}%)" for L in LENGTHS)
        out.append(f"{a}: b_prefill num-3 {'pass' if ok else 'FAIL'} (kl.max ratio {kmax:.2f}, kl.mean ratio {kmean:.2f}, flips {flips}); {gains}")
    stable = all(len({t for _, t in runs[L][a]}) == 1 for L in LENGTHS for a in ARMS)
    out.append(f"tokens equal across rounds in every arm: {stable}")
    go = [f for f in FAMILIES if num3[f][0] and stable and med[32768]["off"] - med[32768][f] >= GAIN_MID * med[32768]["off"]]
    if go:
        best = min(go, key=lambda f: med[32768][f])
        v = f"GO {' '.join(go)} (next: G2 and num-4L with ASTRAL_F16ACC={best})"
    else:
        v = "NO_GO"
    out.append(f"{LABEL} verdict: {v}")
    print("\n".join(out))
    return 0


if __name__ == "__main__":
    sys.exit(verdict(sys.argv[1]))

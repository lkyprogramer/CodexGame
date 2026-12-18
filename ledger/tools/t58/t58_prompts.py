#!/usr/bin/env python3
"""T58: write the ls-diag inputs from the T21 prompts.

usage: t58_prompts.py <t21 ids.json> <run dir>

Per prompt: p_<set>_<case>.ids (first = n - 1, so every step predicts a new token; gen = 256 for
sn / sc and 128 for ln / lc, as T32). manifest.txt lists all 40 (name first gen file), ctl.txt the
first three sn and sc (the diagnosis-off control), fresh.txt the first sn and ln (the fresh-session
control). Calibration / holdout: within each set, even case index = calibration.
"""
import json
import os
import sys

GEN = {"sn": 256, "sc": 256, "ln": 128, "lc": 128}


def lines(entries, o):
    out = []
    for e in entries:
        name = "%s_%d" % (e["set"], e["case"])
        path = os.path.join(o, "p_%s.ids" % name)
        out.append("%s %d %d %s" % (name, len(e["ids"]) - 1, GEN[e["set"]], path))
    return out


def main():
    src, o = sys.argv[1], sys.argv[2]
    entries = sorted(json.load(open(src)), key=lambda e: (["sn", "sc", "ln", "lc"].index(e["set"]), e["case"]))
    for e in entries:
        with open(os.path.join(o, "p_%s_%d.ids" % (e["set"], e["case"])), "w") as f:
            f.write(" ".join(map(str, e["ids"])) + "\n")
    by = {s: [e for e in entries if e["set"] == s] for s in GEN}
    for name, sel in (("manifest.txt", entries), ("ctl.txt", by["sn"][:3] + by["sc"][:3]), ("fresh.txt", by["sn"][:1] + by["ln"][:1])):
        with open(os.path.join(o, name), "w") as f:
            f.write("\n".join(lines(sel, o)) + "\n")
    print("%d prompts" % len(entries))


if __name__ == "__main__":
    main()

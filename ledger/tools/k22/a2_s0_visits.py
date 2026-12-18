#!/usr/bin/env python3
"""K22-A step 2a step 0, per-visit diagnostic (v3.0.151; not part of the frozen verdict of a2_s0_sum.py).
Which global visits (layer 5 / 11 / 17 / 23 and pass) tolerate the low-precision Q K^T forms: per length and visit,
the mean KL and mean output error of i8, i8s and f8 as multiples of kv8's, from an a2_s0.sh run directory.
usage: a2_s0_visits.py RUN_DIR"""
import json
import sys
from pathlib import Path

FORMS = ("i8", "i8s", "f8")


def table(o):
    recs = {}
    tj = Path(o) / "trace" / "trace.jsonl"
    for line in tj.read_text().splitlines():
        r = json.loads(line)
        q = (r.get("attn") or {}).get("qk_sim")
        if q is not None:
            recs.setdefault(int(r["len"]), []).append((r.get("visit"), r.get("layer"), r.get("pass"), q))
    out = []
    for L in sorted(recs):
        for visit, layer, ps, q in sorted(recs[L], key=lambda x: x[0]):
            f = q["forms"]
            k8 = f["kv8"]
            km = sum(k8["kl_per_head"]) / len(k8["kl_per_head"])
            om = sum(k8["out_rel_per_head"]) / len(k8["out_rel_per_head"])
            cells = []
            for x in FORMS:
                m = sum(f[x]["kl_per_head"]) / len(f[x]["kl_per_head"])
                e = sum(f[x]["out_rel_per_head"]) / len(f[x]["out_rel_per_head"])
                cells.append("%s KL %.2fx err %.2fx" % (x, m / km if km else float("nan"), e / om if om else float("nan")))
            out.append("%6d visit %2s layer %2s pass %s: kv8 KL %.2e err %.2e; %s" % (L, visit, layer, ps, km, om, "; ".join(cells)))
    return out


if __name__ == "__main__":
    print("\n".join(table(sys.argv[1])))

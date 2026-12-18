#!/usr/bin/env python3
"""K22-A step 2b, step 0 verdict (k22a2b_s0_contract.json) from an a2b_s0.sh run directory.
Per length, over the 8 global-layer visits x 24 heads of the probed step: the attention output's relative error under the P V
forms of the trace probe (v8: the KV8 cache's V alone; h16: main's K22-N3L; p8s, p8t, p8t_h, p8t_22: FP8 P), its ratio to
v8's, the distance from v8's output, the weight mass error and the f16 overflows.
GO_B: at every length p8t_22's mean output error <= 1.5 x v8's. GO_A: at every length p8t_h's <= 1.5 x v8's and no f16
overflow in p8t_h. Verdict GO_AB (both), GO_B, GO_A or NO_GO. INVALID: trace rc != 0, a length missing, not 8 global visits
with pv_sim or not 24 heads per form at a length, or v8's mean error not above 0.
usage: a2b_s0_sum.py RUN_DIR. Exit 0 for GO_AB / GO_B / GO_A / NO_GO, 1 for INVALID."""
import json
import sys
from pathlib import Path

LENGTHS, VISITS, HEADS, RATIO = (32768, 65536, 130944), 8, 24, 1.5
FORMS = ("v8", "h16", "p8s", "p8t", "p8t_h", "p8t_22")
LABEL = "K22-A step 2b step 0"


def verdict(o):
    o = Path(o)
    bad, out = [], []
    rc = (o / "rc.txt").read_text().strip() if (o / "rc.txt").is_file() else None
    if rc != "trace rc=0":
        bad.append(f"trace: {rc}")
    recs = {}
    tj = o / "trace" / "trace.jsonl"
    for line in (tj.read_text().splitlines() if tj.is_file() else []):
        r = json.loads(line)
        p = (r.get("attn") or {}).get("pv_sim")
        if p is not None:
            recs.setdefault(int(r["len"]), []).append(p)
    for L in LENGTHS:
        if len(recs.get(L, [])) != VISITS:
            bad.append(f"{L}: {len(recs.get(L, []))} global visits with pv_sim, want {VISITS}")
    if bad:
        print("\n".join(["INVALID: " + b for b in bad] + [f"{LABEL} verdict: INVALID"]))
        return 1
    ok = {"a": True, "b": True}
    for L in LENGTHS:
        agg = {}
        for f in FORMS:
            fl = [p["forms"][f] for p in recs[L]]
            orl = [x for q in fl for x in q["out_rel_per_head"]]
            dv = [x for q in fl for x in q["vs_v8_per_head"]]
            me = [x for q in fl for x in q["mass_err_per_head"]]
            if not len(orl) == len(dv) == len(me) == VISITS * HEADS:
                print(f"INVALID: {L} {f}: {len(orl)} heads, want {VISITS * HEADS}\n{LABEL} verdict: INVALID")
                return 1
            agg[f] = (sum(orl) / len(orl), max(orl), sum(dv) / len(dv), sum(me) / len(me), max(abs(x) for x in me), sum(q["f16_overflows"] for q in fl))
        v8 = agg["v8"][0]
        if not v8 > 0:
            print(f"INVALID: {L} v8 mean error {v8}\n{LABEL} verdict: INVALID")
            return 1
        for f in FORMS:
            m, mx, dv, ms, mxa, ov = agg[f]
            out.append(f"{L} {f}: out err mean {m:.3e} max {mx:.3e} ({m / v8:.3f} x v8); from v8 mean {dv:.3e}; "
                       f"mass err mean {ms:+.2e} max |.| {mxa:.2e}; f16 overflows {ov}")
        ok["b"] &= agg["p8t_22"][0] <= RATIO * v8
        ok["a"] &= agg["p8t_h"][0] <= RATIO * v8 and agg["p8t_h"][5] == 0
    v = "GO_AB" if ok["a"] and ok["b"] else "GO_B" if ok["b"] else "GO_A" if ok["a"] else "NO_GO"
    out.append(f"{LABEL} verdict: {v}")
    print("\n".join(out))
    return 0


if __name__ == "__main__":
    sys.exit(verdict(sys.argv[1]))

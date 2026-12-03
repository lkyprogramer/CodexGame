#!/usr/bin/env python3
"""K22-A step 2a, step 0 verdict (k22a2_s0_contract.json) from an a2_s0.sh run directory.
Per length, over the 8 global-layer visits x 24 heads of the probed step: mean and max of KL(exact || form) and of the attention
output's relative error for the forms kv8 (the KV8 cache, accepted by T44), i8, i8s and f8, and the K channel statistics.
GO_I8: at every length, i8's mean KL <= 1.25 x kv8's and i8's mean output error <= 1.25 x kv8's. GO_I8S: not GO_I8, the same for
i8s. NO_GO otherwise. INVALID: trace rc != 0, a length missing, or not 8 global visits with qk_sim at a length.
usage: a2_s0_sum.py RUN_DIR. Exit 0 for GO_I8 / GO_I8S / NO_GO, 1 for INVALID."""
import json
import sys
from pathlib import Path

LENGTHS, VISITS, HEADS, RATIO = (32768, 65536, 130944), 8, 24, 1.25
FORMS = ("kv8", "i8", "i8s", "f8")
LABEL = "K22-A step 2a step 0"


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
        q = (r.get("attn") or {}).get("qk_sim")
        if q is not None:
            recs.setdefault(int(r["len"]), []).append((r.get("visit"), r.get("layer"), q))
    for L in LENGTHS:
        if len(recs.get(L, [])) != VISITS:
            bad.append(f"{L}: {len(recs.get(L, []))} global visits with qk_sim, want {VISITS}")
    if bad:
        print("\n".join(["INVALID: " + b for b in bad] + [f"{LABEL} verdict: INVALID"]))
        return 1
    ok = {"i8": True, "i8s": True}
    for L in LENGTHS:
        agg = {}
        for f in FORMS:
            kl = [x for _, _, q in recs[L] for x in q["forms"][f]["kl_per_head"]]
            orl = [x for _, _, q in recs[L] for x in q["forms"][f]["out_rel_per_head"]]
            pw = [q["forms"][f]["logit_rms_pw"]["mean"] for _, _, q in recs[L]]
            if len(kl) != VISITS * HEADS or len(orl) != VISITS * HEADS:
                print(f"INVALID: {L} {f}: {len(kl)} heads\n{LABEL} verdict: INVALID")
                return 1
            agg[f] = (sum(kl) / len(kl), max(kl), sum(orl) / len(orl), max(orl), sum(pw) / len(pw))
        k8 = agg["kv8"]
        for f in FORMS:
            m, mx, om, omx, pw = agg[f]
            out.append(f"{L} {f}: KL mean {m:.3e} max {mx:.3e} ({m / k8[0]:.2f} x kv8); out err mean {om:.3e} max {omx:.3e} ({om / k8[2]:.2f} x kv8); "
                       f"p-weighted logit rms {pw:.4f}")
        for f in ok:
            ok[f] &= agg[f][0] <= RATIO * k8[0] and agg[f][2] <= RATIO * k8[2]
        ch = [c for _, _, q in recs[L] for c in q["k_channels"]]
        out.append(f"{L} K channels over {len(ch)} (visit, kv head): channel rms max / median up to {max(c['chan_rms_max_over_median'] for c in ch):.1f} "
                   f"(median {sorted(c['chan_rms_max_over_median'] for c in ch)[len(ch) // 2]:.1f}); row crest p99 up to {max(c['row_crest_p99'] for c in ch):.1f}; "
                   f"mean / rms up to {max(c['mean_rms_over_rms'] for c in ch):.2f}")
    v = "GO_I8" if ok["i8"] else "GO_I8S" if ok["i8s"] else "NO_GO"
    out.append(f"{LABEL} verdict: {v}")
    print("\n".join(out))
    return 0


if __name__ == "__main__":
    sys.exit(verdict(sys.argv[1]))

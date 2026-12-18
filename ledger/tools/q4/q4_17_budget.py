#!/usr/bin/env python3
"""Q4-17 step 0: project the Qwen4 device budget at long capacities from receipts already measured.

Usage: q4_17_budget.py <results dir> [--cap N ...] [--out budget.json]

Inputs (under <results dir>, all from earlier queues; nothing runs on a GPU here):
- f03_ledger_20261206/c_16384.json, c_57344.json: P0 sessions (tmax 12) at two capacities, with
  cuMemGetInfo marks (context, weights, session, end), the catalog weight bytes and the state ledger.
- f03_ledger_20261206/t_s.json: the 8192 session with tmax 128 (prefill scratch) and a snapshot.
- q4_13_20261206/S_l.json: the DFlash2 run (draft mark, draft weight bytes).
- inspect_67b537b4/inspect_chunk128.json: catalog groups and the P0 / P1 plans (P1 = dense Q8_0).

Every number below is either a measured byte count or arithmetic on them; "estimate" marks the
rest. The projection assumes the per-token session slope measured between 16,384 and 57,344
holds to the target capacity (only ledger items and capacity-linear scratch grow with it).
"""
import json
import os
import sys

MIB = 1 << 20
QSA_HD = 256  # QSA head dim: one K or V row of a (position, kv head) is QSA_HD f16 values
INDEX_DIM_MIN = 128  # indexer key dim is 128 or 256 (config vs transformers default); 128 bounds the scale bytes from above
TARGET = 204800 + 2048  # 200K input plus the reserve the Inkling contracts used


def fp8_kv_saving(m):
    """Per-token bytes saved by FP8 E4M3 K / V with one f32 scale per (position, layer, kv head, K|V) row (v3.0.235)."""
    kv = m["qsa_kv_per_token"]
    return kv // 2 - kv // (2 * QSA_HD) * 4


def fp8_keys_saving(m):
    """Per-token bytes saved by FP8 block keys with one f32 scale per (block, layer, index head) row; upper bound on the scales."""
    keys = m["block_keys_per_token"]
    return keys * 3 // 4 - keys // INDEX_DIM_MIN


def load(d, rel):
    with open(os.path.join(d, rel)) as f:
        return json.load(f)


def marks(rec):
    return {m["mark"]: m["used"] for m in rec["memory"]["used"]}


def ledger(rec):
    return {r["name"]: r["allocated"] for r in rec["memory"]["ledger"]}


def measure(d):
    c16, c57 = load(d, "f03_ledger_20261206/c_16384.json"), load(d, "f03_ledger_20261206/c_57344.json")
    ts, sl = load(d, "f03_ledger_20261206/t_s.json"), load(d, "q4_13_20261206/S_l.json")
    ins = load(d, "inspect_67b537b4/inspect_chunk128.json")
    m16, m57, mts, msl = marks(c16), marks(c57), marks(ts), marks(sl)
    total = c57["memory"]["total"]
    for r in (c16, ts, sl):
        if r["memory"]["total"] != total or marks(r)["context"] != m57["context"] or marks(r)["weights"] != m57["weights"]:
            raise SystemExit("receipts disagree on total / context / weight marks")
    cap16, cap57 = 16384, 57344
    s16, s57 = m16["session"] - m16["weights"], m57["session"] - m57["weights"]
    slope = (s57 - s16) / (cap57 - cap16)
    if slope != int(slope):
        raise SystemExit("per-token slope is not whole bytes")
    slope = int(slope)
    l57 = ledger(c57)
    kv_tok = l57["qsa_kv"] // cap57
    keys_tok = l57["indexer_block_keys"] // cap57
    if kv_tok * cap57 != l57["qsa_kv"] or keys_tok * cap57 != l57["indexer_block_keys"]:
        raise SystemExit("ledger items are not per-token linear")
    weight_cat = c57["memory"]["weight_bytes"]
    weights_used = m57["weights"] - m57["context"]
    plans = {p["profile"].split()[0]: {i["name"]: i["bytes"] for i in p["device"]} for p in ins["memory_plans"] if p["capacity"] == ins["memory_plans"][0]["capacity"]}
    p0, p1 = plans["P0"], plans["P1"]
    dense = ["gdn", "qsa", "shared_expert", "ple_proj", "lm_head"]
    q8_dense = sum(p0[g] - p1[g] for g in dense)
    q8_hc = p0["hc"] - p1["hc"]
    intercept = s16 - slope * cap16
    tmax128 = (mts["session"] - mts["weights"]) - (intercept + slope * 8192)
    return {
        "total": total,
        "context": m57["context"],
        "weights_used": weights_used,
        "weight_catalog": weight_cat,
        "weight_overshoot": weights_used - weight_cat,
        "session_intercept": intercept,
        "session_slope": slope,
        "ledger_slope": kv_tok + keys_tok,
        "qsa_kv_per_token": kv_tok,
        "block_keys_per_token": keys_tok,
        "tmax128_scratch": tmax128,
        "snapshot": mts["end"] - mts["session"],
        "draft": msl["draft"] - msl["session"],
        "draft_weights": sl["draft_weight_bytes"],
        "q8_dense_saving": q8_dense,
        "q8_hc_saving": q8_hc,
    }


def project(m, cap):
    base = {
        "context": m["context"],
        "weights": m["weights_used"],
        "session_fixed": m["session_intercept"],
        "session_per_token": m["session_slope"] * cap,
        "tmax128_scratch": m["tmax128_scratch"],
        "draft": m["draft"],
        "snapshot": m["snapshot"],
    }
    used = sum(base.values())
    levers = [
        ("fp8_qsa_kv", fp8_kv_saving(m) * cap, False, "K/V f16 -> FP8 E4M3 (1 byte per value plus one f32 scale per row of 256)"),
        ("q8_dense", m["q8_dense_saving"], False, "GDN, QSA, shared expert, PLE projections, lm_head in Q8_0; HC, router, GDN a/b as released"),
        ("fp8_block_keys", fp8_keys_saving(m) * cap, False, "indexer block keys F32 -> FP8 plus one f32 scale per row (at most 10 B per token)"),
        ("weight_arena", m["weight_overshoot"], True, "weights in one arena instead of one allocation per tensor plane; overshoot cause not yet split"),
        ("draft_q8", m["draft_weights"] * 15 // 32, True, "DFlash2 matrices in Q8_0; upper bound (every draft weight counted as a matrix)"),
        ("q8_hc", m["q8_hc_saving"], True, "HC mixers in Q8_0; needs its own KL gate (TandemEngine saw KL 0.0208 -> 0.0777)"),
    ]
    rows, left = [], m["total"] - used
    for name, save, est, what in levers:
        left += save
        rows.append({"lever": name, "saving_mib": round(save / MIB, 1), "estimate": est, "headroom_after_mib": round(left / MIB, 1), "what": what})
    return {
        "capacity": cap,
        "items_mib": {k: round(v / MIB, 1) for k, v in base.items()},
        "used_mib": round(used / MIB, 1),
        "headroom_mib": round((m["total"] - used) / MIB, 1),
        "levers_cumulative": rows,
    }


def fixed_slope(m, levers, draft=True):
    """Bytes independent of capacity and bytes per token, with the given levers applied."""
    fixed = m["context"] + m["weights_used"] + m["session_intercept"] + m["tmax128_scratch"]
    if draft:
        fixed += m["draft"] + m["snapshot"]
    slope = m["session_slope"]
    for name in levers:
        if name == "fp8_qsa_kv":
            slope -= fp8_kv_saving(m)
        elif name == "fp8_block_keys":
            slope -= fp8_keys_saving(m)
        elif name == "q8_dense":
            fixed -= m["q8_dense_saving"]
        elif name == "weight_arena":
            fixed -= m["weight_overshoot"]
        elif name == "draft_q8":
            fixed -= m["draft_weights"] * 15 // 32 if draft else 0
        elif name == "q8_hc":
            fixed -= m["q8_hc_saving"]
        else:
            raise ValueError(name)
    return fixed, slope


def max_capacity(m, levers, draft=True, margin_mib=0):
    """Largest capacity whose projected use leaves margin_mib free, with the given levers applied."""
    fixed, slope = fixed_slope(m, levers, draft)
    return max(0, (m["total"] - margin_mib * MIB - fixed) // slope)


def margin_mib(m, levers, cap, draft=True):
    """Projected free MiB at capacity cap (negative: does not fit)."""
    fixed, slope = fixed_slope(m, levers, draft)
    return round((m["total"] - fixed - slope * cap) / MIB, 1)


STACKS = [
    [],
    ["q8_dense"],
    ["fp8_qsa_kv"],
    ["fp8_qsa_kv", "q8_dense"],
    ["fp8_qsa_kv", "q8_dense", "fp8_block_keys"],
    ["fp8_qsa_kv", "q8_dense", "fp8_block_keys", "weight_arena"],
    ["fp8_qsa_kv", "q8_dense", "fp8_block_keys", "weight_arena", "draft_q8"],
]


def main(argv):
    if len(argv) < 1:
        raise SystemExit(__doc__)
    d, caps, out = argv[0], [], None
    i = 1
    while i < len(argv):
        if argv[i] == "--cap":
            caps.append(int(argv[i + 1]))
            i += 2
        elif argv[i] == "--out":
            out = argv[i + 1]
            i += 2
        else:
            raise SystemExit("unknown argument " + argv[i])
    caps = caps or [32768 + 2048, 65536 + 2048, 131072 + 2048, 163840 + 2048, 204800 + 2048]
    m = measure(d)
    res = {"measured_mib": {k: round(v / MIB, 1) if isinstance(v, int) and v > 100000 else v for k, v in m.items()}, "projections": [project(m, c) for c in caps],
           "max_capacity": [{"levers": s, "spec": max_capacity(m, s), "spec_margin512": max_capacity(m, s, margin_mib=512), "plain": max_capacity(m, s, draft=False), "plain_margin512": max_capacity(m, s, draft=False, margin_mib=512),
                             "spec_free_at_target_mib": margin_mib(m, s, TARGET), "plain_free_at_target_mib": margin_mib(m, s, TARGET, draft=False)} for s in STACKS],
           "target": TARGET}
    s = json.dumps(res, indent=1, ensure_ascii=False)
    if out:
        with open(out, "w") as f:
            f.write(s + "\n")
    print(s)


if __name__ == "__main__":
    main(sys.argv[1:])

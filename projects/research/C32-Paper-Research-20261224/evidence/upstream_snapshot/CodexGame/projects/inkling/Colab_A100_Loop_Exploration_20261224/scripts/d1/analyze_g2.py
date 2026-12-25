#!/usr/bin/env python3
"""Analyze G2 receipts (ab, c, d, ctrl_diff) on Mac and produce g2_summary.txt."""
import gzip
import hashlib
import json
import pathlib
import random
import statistics

RUN = pathlib.Path(__file__).resolve().parent


def load_verified(name: str):
    p = RUN / name
    data = p.read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    exp = (RUN / (name + ".sha256")).read_text().strip()
    assert sha == exp, f"SHA mismatch for {name}: got {sha}, expected {exp}"
    return json.loads(gzip.decompress(data))


def paired_group_bootstrap(group_vals: dict, n_boot=10000, seed=4090):
    rng = random.Random(seed)
    keys = sorted(group_vals.keys())
    g_means = [statistics.mean(group_vals[k]) for k in keys]
    n = len(g_means)
    obs = statistics.mean(g_means)
    boots = []
    for _ in range(n_boot):
        s = 0.0
        for _ in range(n):
            s += g_means[rng.randrange(n)]
        boots.append(s / n)
    boots.sort()
    return obs, boots[int(0.025 * n_boot)], boots[int(0.975 * n_boot)]


def mean_gate_stats(summary: dict, bucket: str, pass_tag: str | None = None):
    keys = [
        k for k in summary
        if k.startswith(bucket + "|") and (pass_tag is None or k.endswith("|" + pass_tag))
    ]
    if not keys:
        return None
    fields = ("f_mean", "f_abs", "f_sat", "g_mean", "g_abs", "g_sat", "inj_ratio")
    out = {"n_gates": len(keys), "n_items": summary[keys[0]]["n"]}
    for f in fields:
        out[f] = statistics.mean(summary[k][f] for k in keys)
    return out


def main():
    lines = []
    out = lines.append

    # Load G1 formal references (ordered by formal_dev.jsonl)
    dev_items = [json.loads(ln) for ln in (RUN / "formal_dev.jsonl").read_text().splitlines() if ln.strip()]
    g1B = load_verified("g1_formal_B.json.gz")
    g1M = load_verified("g1_formal_M.json.gz")
    by_r_B = {r: {x["case_id"]: x for x in g1B["results"][r]} for r in ("1", "2", "3")}
    by_r_M = {r: {x["case_id"]: x for x in g1M["results"][r]} for r in ("1", "2", "3")}

    abB = load_verified("g2_ab_B.json.gz")
    abM = load_verified("g2_ab_M.json.gz")
    cB = load_verified("g2_c_B.json.gz")
    cM = load_verified("g2_c_M.json.gz")
    dswap = load_verified("g2_d_swap.json.gz")
    ctrl_diff = json.loads((RUN / "g2_ctrl_diff.json").read_text())

    out("=== G2a: Identity Negative Control (sub8) ===")
    for tag, d in (("B", abB), ("M", abM)):
        out(f"Model {tag}: elapsed={d['elapsed_s']:.1f}s peak={d['peak_allocated']/2**30:.2f}GiB")
        for r in ("R1", "R2", "R3"):
            x = d["g2a"][r]
            out(f"  {r}: max_abs_logits_diff={x['max_abs_logits_diff']:.6g} calls={x['total_calls']}/{x['expected_calls']} ok={x['ok']}")

    out("\n=== G2b: 48-Gate Telemetry Overview (formal_dev, n=64) ===")
    out(f"{'model':<5} {'depth':<5} {'pass':<4} {'bucket':<9} {'n':>3} {'f_mean':>8} {'f_abs':>7} {'f_sat%':>7} {'g_mean':>8} {'g_abs':>7} {'g_sat%':>7} {'inj':>7}")
    for tag, d in (("B", abB), ("M", abM)):
        for r, ptag in (("R2", "p2"), ("R3", "p2"), ("R3", "p3")):
            s = mean_gate_stats(d["g2b"][r], "ALL", ptag)
            out(f"{tag:<5} {r:<5} {ptag:<4} {'ALL':<9} {s['n_items']:3d} {s['f_mean']:+8.4f} {s['f_abs']:7.4f} {100*s['f_sat']:6.2f}% {s['g_mean']:+8.4f} {s['g_abs']:7.4f} {100*s['g_sat']:6.2f}% {s['inj_ratio']:7.4f}")
        for ptag in ("p2", "p3"):
            for bkt in ("fixed", "broken", "both_ok", "both_err"):
                s = mean_gate_stats(d["g2b"]["R3"], bkt, ptag)
                if s is not None:
                    out(f"{tag:<5} {'R3':<5} {ptag:<4} {bkt:<9} {s['n_items']:3d} {s['f_mean']:+8.4f} {s['f_abs']:7.4f} {100*s['f_sat']:6.2f}% {s['g_mean']:+8.4f} {s['g_abs']:7.4f} {100*s['g_sat']:6.2f}% {s['inj_ratio']:7.4f}")

        # Top 5 gates at R3 p3 by inj_ratio (ALL)
        p3_all = [(k, v) for k, v in d["g2b"]["R3"].items() if k.startswith("ALL|") and k.endswith("|p3")]
        p3_all.sort(key=lambda kv: -kv[1]["inj_ratio"])
        out(f"  [{tag}] Top 5 R3 p3 gates by inj_ratio:")
        for k, v in p3_all[:5]:
            out(f"    {k:<18} f_abs={v['f_abs']:.4f} f_sat={100*v['f_sat']:.1f}% g_abs={v['g_abs']:.4f} g_sat={100*v['g_sat']:.1f}% inj={v['inj_ratio']:.4f}")

        # Top 5 gates at R3 p3 where |inj(fixed) - inj(broken)| is largest
        diffs = []
        for k, vf in d["g2b"]["R3"].items():
            if not (k.startswith("fixed|") and k.endswith("|p3")):
                continue
            kb = "broken|" + k.split("|", 1)[1]
            if kb not in d["g2b"]["R3"]:
                continue
            vb = d["g2b"]["R3"][kb]
            diffs.append((abs(vf["inj_ratio"] - vb["inj_ratio"]), k.split("|", 1)[1], vf, vb))
        if diffs:
            diffs.sort(key=lambda x: -x[0])
            out(f"  [{tag}] Top 5 R3 p3 gates by |inj(fixed) - inj(broken)|:")
            for ad, tail, vf, vb in diffs[:5]:
                out(f"    {tail:<14} fix_inj={vf['inj_ratio']:.4f} brk_inj={vb['inj_ratio']:.4f} diff={vf['inj_ratio']-vb['inj_ratio']:+.4f} fix_fsat={100*vf['f_sat']:.1f}% brk_fsat={100*vb['f_sat']:.1f}%")

        # Saturation summary across all 48 gates at R2 p2 vs R3 p3
        p2_r2 = [v for k, v in d["g2b"]["R2"].items() if k.startswith("ALL|") and k.endswith("|p2")]
        p3_r3 = [v for k, v in d["g2b"]["R3"].items() if k.startswith("ALL|") and k.endswith("|p3")]
        max_fsat_r2 = max(v["f_sat"] for v in p2_r2)
        max_gsat_r2 = max(v["g_sat"] for v in p2_r2)
        max_fsat_r3 = max(v["f_sat"] for v in p3_r3)
        max_gsat_r3 = max(v["g_sat"] for v in p3_r3)
        out(f"  [{tag}] Max gate sat%: R2_p2(f={100*max_fsat_r2:.1f}%, g={100*max_gsat_r2:.1f}%) R3_p3(f={100*max_fsat_r3:.1f}%, g={100*max_gsat_r3:.1f}%)")

    out("\n=== G2c: R1 Negative Control & Controlled Ablations at R2 ===")
    for tag, d in (("B", cB), ("M", cM)):
        out(f"\nModel {tag}: R1_NEG_CTRL max_diff={d['r1_neg_ctrl_diff']:.6g} elapsed={d['elapsed_s']:.1f}s peak={d['peak_allocated']/2**30:.2f}GiB")
        beq = d.get("batch_eq_check")
        if beq:
            out(f"  BATCH_ISOLATION bs={beq['batch_size']}: dup4_logits={beq['dup4_max_abs_logits']:.6g} b1_vs_bs_mean_nll_diff={beq['b1_vs_bs_mean_nll_diff']:+.6f} b1_vs_bs_max_abs_nll={beq['b1_vs_bs_max_abs_nll']:.6f}")
        out(f"  sub16 base: mean_nll={d['half16']['base_mean_nll']:.4f} acc={d['half16']['base_acc']:.3f}")
        half_top = sorted(d["half16"]["rows"], key=lambda r: -r["mean_abs_delta_nll"])[:5]
        out("  Top 5 half-core blocks (sub16 by mean_abs_delta_nll):")
        for r in half_top:
            out(f"    {r['name']:<18} dNLL={r['delta_nll']:+.4f} abs={r['mean_abs_delta_nll']:.4f} acc={r['acc']:.3f} ({r['delta_acc']:+.3f})")
        single_top = sorted(d["single16"]["rows"], key=lambda r: -r["mean_abs_delta_nll"])[:6]
        out("  Top 6 single-layer probes (sub16 by mean_abs_delta_nll):")
        for r in single_top:
            out(f"    {r['name']:<18} dNLL={r['delta_nll']:+.4f} abs={r['mean_abs_delta_nll']:.4f} acc={r['acc']:.3f} ({r['delta_acc']:+.3f})")
        out(f"  confirm64 (base: mean_nll={d['confirm64']['base_mean_nll']:.4f} acc={d['confirm64']['base_acc']:.3f}):")
        out(f"    {'name':<18} {'dNLL':>8} {'abs_dNLL':>9} {'acc':>7} {'dAcc':>8}")
        for r in d["confirm64"]["rows"]:
            out(f"    {r['name']:<18} {r['delta_nll']:+8.4f} {r['mean_abs_delta_nll']:9.4f} {r['acc']:7.3f} {r['delta_acc']:+8.3f}")

    out("\n=== G2d: Whole-Controller 144-Matrix Swap (B <-> M) ===")
    out(f"elapsed={dswap['elapsed_s']:.1f}s peak={dswap['peak_allocated']/2**30:.2f}GiB")
    fams = sorted({it["family"] for it in dev_items})
    for host, donor, native_by_r in (("B", "M", by_r_B), ("M", "B", by_r_M)):
        key = f"{host}_with_{donor}_ctrl"
        sw = dswap["swaps"][key]
        beq = (dswap.get("batch_eq_check") or {}).get(host)
        # restore check vs g1_formal R3 first 4 items
        ref4 = [native_by_r["3"][it["case_id"]]["mean_nll"] for it in dev_items[:4]]
        got4 = sw["restore_check_4"]
        max_rest_diff = max(abs(a - b) for a, b in zip(ref4, got4))
        out(f"\nSwap {host} <- {donor} (restore_check_4 max_abs_diff={max_rest_diff:.6g}):")
        if beq:
            out(f"  BATCH_ISOLATION bs={beq['batch_size']}: dup4_logits={beq['dup4_max_abs_logits']:.6g} b1_vs_bs_mean_nll_diff={beq['b1_vs_bs_mean_nll_diff']:+.6f} b1_vs_bs_max_abs_nll={beq['b1_vs_bs_max_abs_nll']:.6f}")

        # Primary native baseline: matched batch_size from G2d receipt
        g1_r2 = [native_by_r["2"][it["case_id"]]["mean_nll"] for it in dev_items]
        g1_r3 = [native_by_r["3"][it["case_id"]]["mean_nll"] for it in dev_items]
        nat_r2 = sw["R2_native"]["nlls"]
        nat_r3 = sw["R3_native"]["nlls"]
        sw_r2 = sw["R2_swapped"]["nlls"]
        sw_r3 = sw["R3_swapped"]["nlls"]
        nat_a2 = sw["R2_native"]["tf_exact_acc"]
        nat_a3 = sw["R3_native"]["tf_exact_acc"]
        bs_tag = f"bs={beq['batch_size']}" if beq else "matched"

        out(f"  g1_formal {host} (bs=1): R2={statistics.mean(g1_r2):.4f} R3={statistics.mean(g1_r3):.4f} G={statistics.mean(a-b for a,b in zip(g1_r2, g1_r3)):+.4f}")
        out(f"  Native {host} ({bs_tag}): R2={statistics.mean(nat_r2):.4f} R3={statistics.mean(nat_r3):.4f} G={statistics.mean(a-b for a,b in zip(nat_r2, nat_r3)):+.4f} (tf_acc R2={nat_a2:.3f} R3={nat_a3:.3f})")
        out(f"  Swap   {host}<-{donor} ({bs_tag}): R2={sw['R2_swapped']['mean_nll']:.4f} R3={sw['R3_swapped']['mean_nll']:.4f} G={statistics.mean(a-b for a,b in zip(sw_r2, sw_r3)):+.4f} (tf_acc R2={sw['R2_swapped']['tf_exact_acc']:.3f} R3={sw['R3_swapped']['tf_exact_acc']:.3f})")

        for label, diffs_list in (
            ("dNLL_R2 (swap-native)", [a - b for a, b in zip(sw_r2, nat_r2)]),
            ("dNLL_R3 (swap-native)", [a - b for a, b in zip(sw_r3, nat_r3)]),
            ("dG      (swap-native)", [(s2 - s3) - (n2 - n3) for s2, s3, n2, n3 in zip(sw_r2, sw_r3, nat_r2, nat_r3)]),
        ):
            gmap = {}
            for it, dv in zip(dev_items, diffs_list):
                gmap.setdefault(it["group_id"], []).append(dv)
            obs, lo, hi = paired_group_bootstrap(gmap)
            out(f"  {label}: {obs:+.4f} [{lo:+.4f}, {hi:+.4f}]")

        out(f"  {'family':<13} {'nat_R2':>7} {'sw_R2':>7} {'dR2':>7} {'nat_R3':>7} {'sw_R3':>7} {'dR3':>7} {'nat_G':>7} {'sw_G':>7}")
        for fam in fams:
            idxs = [i for i, it in enumerate(dev_items) if it["family"] == fam]
            nr2 = statistics.mean(nat_r2[i] for i in idxs)
            sr2 = statistics.mean(sw_r2[i] for i in idxs)
            nr3 = statistics.mean(nat_r3[i] for i in idxs)
            sr3 = statistics.mean(sw_r3[i] for i in idxs)
            out(f"  {fam:<13} {nr2:7.3f} {sr2:7.3f} {sr2-nr2:+7.3f} {nr3:7.3f} {sr3:7.3f} {sr3-nr3:+7.3f} {nr2-nr3:+7.3f} {sr2-sr3:+7.3f}")

    out("\n=== Controller & MessageAttnResidual Weight Diff (B vs M) ===")
    for k, v in ctrl_diff["message_attn_residual"].items():
        out(f"  {k}: shape={v['shape']} l2_B={v['l2_B']:.4f} l2_M={v['l2_M']:.4f} l2_diff={v['l2_diff']:.4f} rel={v['rel_diff_vs_B']:.4f} cos={v['cos_BM']:.4f} max_abs={v['max_abs_diff']:.4f}")
    out("  144 MessageGate matrices summary:")
    for kind, v in ctrl_diff["gate_summary_by_kind"].items():
        out(f"    {kind:<18} n={v['count']} l2_B={v['mean_l2_B']:.4f} l2_M={v['mean_l2_M']:.4f} l2_diff={v['mean_l2_diff']:.4f} rel={v['mean_rel_diff']:.4f} mean_cos={v['mean_cos']:.4f} min_cos={v['min_cos']:.4f} max_abs={v['max_abs_diff']:.4f}")

    text = "\n".join(lines) + "\n"
    (RUN / "g2_summary.txt").write_text(text)
    print(text, end="")


if __name__ == "__main__":
    main()

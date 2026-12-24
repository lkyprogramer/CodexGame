#!/usr/bin/env python3
"""Analyze G3 blind holdout (formal_confirm.jsonl), multi-seed stability, OOD, and M transfer."""
import gzip
import hashlib
import json
import pathlib
import random
import statistics

RUN = pathlib.Path(__file__).resolve().parent
G3_DIR = RUN / "g3"

ARM_ORDER = [
    "g3a_c22_hard",
    "g3a_c32_hard",
    "g3a_c32_kl",
    "g3b_ctrl_c22_hard",
    "g3b_ctrl_c32_hard",
    "g3b_ctrl_c32_kl",
    "g3b_ctrl_c32_kl_s4091",
    "g3b_ctrl_c32_kl_s4092",
    "g3b_lora_c32_kl",
    "g3b_ctrl_gt_ref",
]


def load_verified(path: pathlib.Path):
    raw = path.read_bytes()
    exp = path.with_suffix(path.suffix + ".sha256").read_text().strip()
    got = hashlib.sha256(raw).hexdigest()
    assert got == exp, f"SHA mismatch for {path.name}: got {got}, exp {exp}"
    return json.loads(gzip.decompress(raw))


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


def main():
    lines = []
    out = lines.append

    confirm_items = [json.loads(ln) for ln in (RUN / "formal_confirm.jsonl").read_text().splitlines() if ln.strip()]
    fams = sorted({it["family"] for it in confirm_items})
    conf = load_verified(G3_DIR / "g3_confirm_results.json.gz")

    def pair_ci(label, na, ea, nb, eb):
        gn, ga = {}, {}
        for it, x1, e1, x2, e2 in zip(confirm_items, na, ea, nb, eb):
            g = it["group_id"]
            gn.setdefault(g, []).append(x1 - x2)
            ga.setdefault(g, []).append(float(e1) - float(e2))
        no, nl, nh = paired_group_bootstrap(gn)
        ao, al, ah = paired_group_bootstrap(ga)
        out(f"  {label:<38} dNLL={no:+.4f} [{nl:+.4f},{nh:+.4f}]  dAcc={ao:+.4f} [{al:+.4f},{ah:+.4f}]")

    # Multi-seed dev check
    out("=== Multi-Seed Replication on formal_dev.jsonl (g3b_ctrl_c32_kl) ===")
    for name in ("g3b_ctrl_c32_kl", "g3b_ctrl_c32_kl_s4091", "g3b_ctrl_c32_kl_s4092"):
        r = load_verified(G3_DIR / f"{name}_receipt.json.gz")
        pts = [f"s{x['step']}={x['dev_r2_nll']:.4f}({x['dev_r2_acc']:.3f})" for x in r["history"] if "dev_r2_nll" in x]
        out(
            f"  {name:<22} seed={r['seed']} best=s{r['best_step']} "
            f"R2={r['best_r2']['mean_nll']:.4f}({r['best_r2']['acc']:.3f}) "
            f"R3={r['best_r3']['mean_nll']:.4f}({r['best_r3']['acc']:.3f}) | " + " -> ".join(pts)
        )

    # PART A
    pa = conf["part_a"]
    b0_n, b0_e = pa["B0"]["nlls"], pa["B0"]["exacts"]
    f3_n, f3_e = pa["F3"]["nlls"], pa["F3"]["exacts"]
    l_b0, l_f3 = pa["B0"]["mean_nll"], pa["F3"]["mean_nll"]
    gap = l_b0 - l_f3
    out(f"\n=== PART A: BLIND HOLDOUT formal_confirm.jsonl (n={conf['confirm_n']}, sha={conf['confirm_sha256'][:12]}, bs=16, CHUNK=32) ===")
    out(f"target_tok_lens={conf['confirm_target_tok_lens']} elapsed={conf['elapsed_s']:.1f}s peak={conf['peak_allocated']/2**30:.2f}GiB")
    out(f"Untrained B0 (R2): NLL={l_b0:.4f} Acc={pa['B0']['acc']:.3f}")
    out(f"Untrained F3 (R3): NLL={l_f3:.4f} Acc={pa['F3']['acc']:.3f} (gap={gap:+.4f})")
    out(f"\n{'arm':<22} {'R2_NLL':>7} {'R2_Acc':>6} {'Gap%':>6} {'R3_NLL':>7} {'R3_Acc':>6} {'R1_diff':>8}")
    for arm in ARM_ORDER:
        a = pa["arms"][arm]
        gp = 100.0 * (l_b0 - a["R2"]["mean_nll"]) / gap if gap > 0 else 0.0
        out(
            f"{arm:<22} {a['R2']['mean_nll']:7.4f} {a['R2']['acc']:6.3f} {gp:+5.1f}% "
            f"{a['R3']['mean_nll']:7.4f} {a['R3']['acc']:6.3f} {a['R1_8_max_abs_logits_diff']:8.5g}"
        )

    out("\nPart A Paired Group-Clustered Bootstrap 95% CIs (10,000 samples, seed=4090):")
    for arm in ARM_ORDER:
        a = pa["arms"][arm]
        pair_ci(f"{arm} - B0", a["R2"]["nlls"], a["R2"]["exacts"], b0_n, b0_e)
    out("")
    for a_name, b_name in (
        ("g3b_ctrl_c32_kl", "g3b_ctrl_c22_hard"),
        ("g3b_ctrl_c32_kl_s4091", "g3b_ctrl_c22_hard"),
        ("g3b_ctrl_c32_kl_s4092", "g3b_ctrl_c22_hard"),
        ("g3b_ctrl_c32_hard", "g3b_ctrl_c22_hard"),
        ("g3b_lora_c32_kl", "g3b_ctrl_c32_kl"),
        ("g3b_ctrl_gt_ref", "g3b_ctrl_c32_kl"),
        ("g3b_ctrl_c32_kl (R3)", "F3 (R3)"),
    ):
        if a_name == "g3b_ctrl_c32_kl (R3)":
            ar = pa["arms"]["g3b_ctrl_c32_kl"]["R3"]
            pair_ci("g3b_ctrl_c32_kl(R3) - F3(R3)", ar["nlls"], ar["exacts"], f3_n, f3_e)
        else:
            ar, br = pa["arms"][a_name]["R2"], pa["arms"][b_name]["R2"]
            pair_ci(f"{a_name} - {b_name}", ar["nlls"], ar["exacts"], br["nlls"], br["exacts"])

    out("\nPart A Per-Family Confirm R2 NLL (Acc):")
    out(f"{'arm':<22}" + "".join(f" {f[:10]:>13}" for f in fams))
    def frow(lbl, ns, es):
        cells = []
        for f in fams:
            idxs = [i for i, it in enumerate(confirm_items) if it["family"] == f]
            cells.append(f" {statistics.mean(ns[i] for i in idxs):6.3f}({statistics.mean(es[i] for i in idxs):.2f})")
        out(f"{lbl:<22}" + "".join(cells))
    frow("B0 (R2)", b0_n, b0_e)
    frow("F3 (R3)", f3_n, f3_e)
    for arm in ("g3b_ctrl_c22_hard", "g3b_ctrl_c32_hard", "g3b_ctrl_c32_kl", "g3b_ctrl_c32_kl_s4091", "g3b_ctrl_c32_kl_s4092", "g3b_ctrl_gt_ref"):
        frow(arm, pa["arms"][arm]["R2"]["nlls"], pa["arms"][arm]["R2"]["exacts"])

    # 3-seed summary
    s_nlls = [pa["arms"][k]["R2"]["mean_nll"] for k in ("g3b_ctrl_c32_kl", "g3b_ctrl_c32_kl_s4091", "g3b_ctrl_c32_kl_s4092")]
    s_accs = [pa["arms"][k]["R2"]["acc"] for k in ("g3b_ctrl_c32_kl", "g3b_ctrl_c32_kl_s4091", "g3b_ctrl_c32_kl_s4092")]
    out(f"\n3-Seed g3b_ctrl_c32_kl Confirm Mean±Std: NLL={statistics.mean(s_nlls):.4f}±{statistics.stdev(s_nlls):.4f}  Acc={statistics.mean(s_accs):.3f}±{statistics.stdev(s_accs):.3f}  Gap%={100*(l_b0-statistics.mean(s_nlls))/gap:+.1f}%")

    # PART B
    pb = conf["part_b"]
    lb0, lf3 = pb["B0"]["mean_nll"], pb["F3"]["mean_nll"]
    gapb = lb0 - lf3
    out(f"\n=== PART B: STANDARD UNBATCHED REPLICATION (bs=1, LPW_CHUNK=8, formal_confirm n=64) ===")
    out(f"  B0 (R2): NLL={lb0:.4f} Acc={pb['B0']['acc']:.3f}")
    out(f"  F3 (R3): NLL={lf3:.4f} Acc={pb['F3']['acc']:.3f} (gap={gapb:+.4f})")
    for arm in ("g3b_ctrl_c22_hard", "g3b_ctrl_c32_kl"):
        a = pb["arms"][arm]
        gp = 100.0 * (lb0 - a["R2"]["mean_nll"]) / gapb if gapb > 0 else 0.0
        r3_str = f" R3={a['R3']['mean_nll']:.4f}(acc={a['R3']['acc']:.3f})" if "R3" in a else ""
        out(f"  {arm:<20} R2={a['R2']['mean_nll']:.4f}(acc={a['R2']['acc']:.3f}) Gap={gp:+.1f}%{r3_str} R1_diff={a['R1_8_max_abs_logits_diff']:.5g}")
    pair_ci("c32_kl - B0 (bs=1,CH=8)", pb["arms"]["g3b_ctrl_c32_kl"]["R2"]["nlls"], pb["arms"]["g3b_ctrl_c32_kl"]["R2"]["exacts"], pb["B0"]["nlls"], pb["B0"]["exacts"])
    pair_ci("c32_kl - c22_hard (bs=1,CH=8)", pb["arms"]["g3b_ctrl_c32_kl"]["R2"]["nlls"], pb["arms"]["g3b_ctrl_c32_kl"]["R2"]["exacts"], pb["arms"]["g3b_ctrl_c22_hard"]["R2"]["nlls"], pb["arms"]["g3b_ctrl_c22_hard"]["R2"]["exacts"])

    # PART C OOD
    pc = conf["part_c_ood"]
    out(f"\n=== PART C: OOD GENERAL-TEXT SAFETY (cases.json, n=8, bs=1, LPW_CHUNK=8) ===")
    out(f"  B0 (R2): mean={pc['B0']['mean_nll']:.4f}  F3 (R3): mean={pc['F3']['mean_nll']:.4f}")
    out(f"  c22_hard (R2): mean={pc['arms']['g3b_ctrl_c22_hard']['R2']['mean_nll']:.4f} (dB0={pc['arms']['g3b_ctrl_c22_hard']['R2']['mean_nll']-pc['B0']['mean_nll']:+.4f})")
    out(f"  c32_kl   (R2): mean={pc['arms']['g3b_ctrl_c32_kl']['R2']['mean_nll']:.4f} (dB0={pc['arms']['g3b_ctrl_c32_kl']['R2']['mean_nll']-pc['B0']['mean_nll']:+.4f})")
    out(f"  c32_kl   (R3): mean={pc['arms']['g3b_ctrl_c32_kl']['R3']['mean_nll']:.4f} (dF3={pc['arms']['g3b_ctrl_c32_kl']['R3']['mean_nll']-pc['F3']['mean_nll']:+.4f})")
    out("  per-case (B0 | F3 | c22_R2 | c32_R2 | c32_R3):")
    for i, cid in enumerate(pc["case_ids"]):
        out(
            f"    {cid}: {pc['B0']['nlls'][i]:.3f} | {pc['F3']['nlls'][i]:.3f} | "
            f"{pc['arms']['g3b_ctrl_c22_hard']['R2']['nlls'][i]:.3f} | "
            f"{pc['arms']['g3b_ctrl_c32_kl']['R2']['nlls'][i]:.3f} | "
            f"{pc['arms']['g3b_ctrl_c32_kl']['R3']['nlls'][i]:.3f}"
        )

    # PART D M transfer
    pd = conf["part_d_transfer_M"]
    mn2, mn3 = pd["M_native"]["R2"], pd["M_native"]["R3"]
    mt2, mt3 = pd["M_plus_B_c32_kl"]["R2"], pd["M_plus_B_c32_kl"]["R3"]
    out(f"\n=== PART D: ZERO-SHOT CROSS-MODEL TRANSFER (M + B's g3b_ctrl_c32_kl delta, bs=16, CHUNK=32) ===")
    out(f"  M native:       R2={mn2['mean_nll']:.4f}(acc={mn2['acc']:.3f})  R3={mn3['mean_nll']:.4f}(acc={mn3['acc']:.3f})")
    out(f"  M + B_c32_kl:   R2={mt2['mean_nll']:.4f}(acc={mt2['acc']:.3f})  R3={mt3['mean_nll']:.4f}(acc={mt3['acc']:.3f})")
    pair_ci("M+B_c32_kl(R2) - M_nat(R2)", mt2["nlls"], mt2["exacts"], mn2["nlls"], mn2["exacts"])
    pair_ci("M+B_c32_kl(R3) - M_nat(R3)", mt3["nlls"], mt3["exacts"], mn3["nlls"], mn3["exacts"])

    text = "\n".join(lines) + "\n"
    (RUN / "g3_confirm_summary.txt").write_text(text)
    print(text, end="")


if __name__ == "__main__":
    main()

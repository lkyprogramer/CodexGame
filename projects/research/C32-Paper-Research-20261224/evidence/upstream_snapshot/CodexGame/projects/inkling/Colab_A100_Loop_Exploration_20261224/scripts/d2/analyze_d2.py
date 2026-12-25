#!/usr/bin/env python3
"""Statistical analysis of Direction 2 Phase 2 results (10,000x sequence-clustered paired bootstrap)."""
import json
import pathlib
import random
import statistics
import sys


def seq_ratio(per_seq, idxs):
    num = sum(per_seq[i]["sum_accepted"] for i in idxs)
    den = sum(per_seq[i]["n_blocks"] for i in idxs)
    return num / den if den else 0.0


def paired_bootstrap_ci(seq_a, seq_b, n_boot=10000, seed=4090):
    """Return point estimate and 95% CI of mean_accepted(A) - mean_accepted(B), clustered by sequence."""
    assert len(seq_a) == len(seq_b)
    n = len(seq_a)
    for a, b in zip(seq_a, seq_b):
        assert a["seq_idx"] == b["seq_idx"] and a["n_blocks"] == b["n_blocks"]
    all_idx = list(range(n))
    point = seq_ratio(seq_a, all_idx) - seq_ratio(seq_b, all_idx)
    rng = random.Random(seed)
    diffs = []
    for _ in range(n_boot):
        samp = [rng.randrange(n) for _ in range(n)]
        diffs.append(seq_ratio(seq_a, samp) - seq_ratio(seq_b, samp))
    diffs.sort()
    lo = diffs[int(0.025 * n_boot)]
    hi = diffs[int(0.975 * n_boot)]
    return point, lo, hi


def main():
    path = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else pathlib.Path(__file__).resolve().parent / "d2/d2_phase2_results.json"
    data = json.loads(path.read_text())
    arms = data["arms"]
    order = ["d2_zs", "d2_fc_only_dpace", "d2_full_uniform", "d2_full_dpace", "d2_full_dpace_sel", "d2_full_dpace_s4091"]

    lines = []
    lines.append(f"# Direction 2 Phase 2 Summary (taps={data['taps']}, mode={data['mode']}, bs={data['batch_size']})")
    lines.append(f"train_windows={data['train_windows']} | mask_emb_diff={data['mask_emb_max_abs_diff']:.2e} | elapsed_s={data['elapsed_s']:.1f} | peak_GiB={data['peak_alloc_GiB']:.2f}")
    lines.append(f"Winner (selected strictly on dev): {data['winner']}")
    lines.append("")
    lines.append("Arm                  | Params     | Ep | Dev s7 | Dev s1 | Test s7 sel (raw)  | Test s1 sel (raw)  | s1 NLL | p1_raw(s1)")
    lines.append("-" * 120)
    for name in order:
        if name not in arms:
            continue
        a = arms[name]
        ds7 = a["dev_best"]["stride7_sel"]["mean_accepted"]
        ds1 = a["dev_best"]["stride1_sel"]["mean_accepted"]
        ts7s = a["test"]["stride7_sel"]["mean_accepted"]
        ts7r = a["test"]["stride7_raw"]["mean_accepted"]
        ts1s = a["test"]["stride1_sel"]["mean_accepted"]
        ts1r = a["test"]["stride1_raw"]["mean_accepted"]
        nll = a["test"]["stride1_sel"].get("mean_nll", float("nan"))
        p1r = a["test"]["stride1_sel"]["pos1_raw_match"]
        lines.append(
            f"{name:<20} | {a['trainable_params']:>10,} | {a['best_epoch']:>2} | {ds7:>6.4f} | {ds1:>6.4f} | {ts7s:>6.4f} ({ts7r:>6.4f})    | {ts1s:>6.4f} ({ts1r:>6.4f})    | {nll:>6.4f} | {p1r:>6.4f}"
        )

    lines.append("")
    lines.append("## Per-position prefix hit rates (test stride=1 selector) & pos NLL")
    for name in order:
        if name not in arms:
            continue
        t = arms[name]["test"]["stride1_sel"]
        hits = [round(x, 4) for x in t["prefix_hit_rate"]]
        nlls = [round(x, 4) for x in t.get("pos_nll", [])]
        lines.append(f"  {name:<20}: hits={hits} | pos_nll={nlls}")

    lines.append("")
    lines.append("## Paired Sequence-Clustered Bootstrap (10,000x, 95% CI) on Test")
    pairs = [
        ("d2_fc_only_dpace", "d2_zs"),
        ("d2_full_uniform", "d2_zs"),
        ("d2_full_dpace", "d2_zs"),
        ("d2_full_dpace_sel", "d2_zs"),
        ("d2_full_dpace_s4091", "d2_zs"),
        ("d2_full_dpace", "d2_full_uniform"),
        ("d2_full_dpace_sel", "d2_full_dpace"),
        ("d2_full_dpace", "d2_fc_only_dpace"),
        ("d2_full_dpace_s4091", "d2_full_dpace"),
    ]
    for metric in ("stride7_sel", "stride1_sel"):
        lines.append(f"### Metric: {metric}")
        for a_name, b_name in pairs:
            if a_name not in arms or b_name not in arms:
                continue
            pt, lo, hi = paired_bootstrap_ci(
                arms[a_name]["test"][metric]["per_seq"],
                arms[b_name]["test"][metric]["per_seq"],
            )
            sig = " *" if (lo > 0 or hi < 0) else ""
            lines.append(f"  {a_name:<20} - {b_name:<20} = {pt:+.4f} [{lo:+.4f}, {hi:+.4f}]{sig}")

    # 2-seed summary for full_dpace
    if "d2_full_dpace" in arms and "d2_full_dpace_s4091" in arms:
        s7_vals = [arms[k]["test"]["stride7_sel"]["mean_accepted"] for k in ("d2_full_dpace", "d2_full_dpace_s4091")]
        s1_vals = [arms[k]["test"]["stride1_sel"]["mean_accepted"] for k in ("d2_full_dpace", "d2_full_dpace_s4091")]
        lines.append("")
        lines.append(f"2-seed d2_full_dpace: test s7={statistics.mean(s7_vals):.4f} ± {statistics.stdev(s7_vals):.4f}, s1={statistics.mean(s1_vals):.4f} ± {statistics.stdev(s1_vals):.4f}")

    # 4090 throughput projection (sensitivity table using measured R2 vs R3 step costs)
    # From project doc: R2 decode baseline ~185 tok/s, R3+DFlash2 ~250-260 tok/s? Let's parameterize cleanly!
    lines.append("")
    lines.append("## 4090 Throughput Projection (Analytical, Pending On-Card SM89 Verification)")
    lines.append("Model: tok/s = mean_accepted / (t_verify_R2 + t_draft_df2); assume t_verify_R2 ~= 14.0-16.0 ms/step (draft ~2.0 ms -> t_step ~ 16-18 ms/round, or verify relative to R3)")
    zs_s1 = arms["d2_zs"]["test"]["stride1_sel"]["mean_accepted"]
    w_name = data["winner"]["name"]
    w_s1 = arms[w_name]["test"]["stride1_sel"]["mean_accepted"]
    for t_step_ms in (14.0, 15.0, 16.0, 17.0, 18.0):
        r2_zs_tps = zs_s1 / (t_step_ms / 1000.0)
        r2_w_tps = w_s1 / (t_step_ms / 1000.0)
        lines.append(f"  t_round={t_step_ms:4.1f} ms | R2+ZS({zs_s1:.3f})={r2_zs_tps:5.1f} tok/s | R2+{w_name}({w_s1:.3f})={r2_w_tps:5.1f} tok/s | gain={r2_w_tps - r2_zs_tps:+.1f} tok/s")

    txt = "\n".join(lines) + "\n"
    out_path = path.parent / "d2_phase2_summary.txt"
    out_path.write_text(txt)
    print(txt)


if __name__ == "__main__":
    main()

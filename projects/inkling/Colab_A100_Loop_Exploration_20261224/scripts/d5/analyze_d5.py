#!/usr/bin/env python3
"""Statistical analysis of Direction 5 (LoopQuant) results (10,000x sequence-clustered paired bootstrap)."""
import json
import pathlib
import random
import statistics
import sys


def seq_mean_kl(per_seq, idxs):
    return sum(per_seq[i]["sum_kl"] for i in idxs) / max(1, sum(per_seq[i]["n_pos"] for i in idxs))


def seq_flip_rate(per_seq, idxs):
    return sum(per_seq[i]["n_flips"] for i in idxs) / max(1, sum(per_seq[i]["n_pos"] for i in idxs))


def seq_dnll(per_seq, idxs):
    return sum(per_seq[i]["sum_nll_q"] - per_seq[i]["sum_nll_ref"] for i in idxs) / max(1, sum(per_seq[i]["n_pos"] for i in idxs))


def paired_boot(seq_a, seq_b, fn, n_boot=10000, seed=4090):
    assert len(seq_a) == len(seq_b)
    n = len(seq_a)
    all_idx = list(range(n))
    pt = fn(seq_a, all_idx) - fn(seq_b, all_idx)
    rng = random.Random(seed)
    diffs = sorted(fn(seq_a, [rng.randrange(n) for _ in range(n)]) - fn(seq_b, [rng.randrange(n) for _ in range(n)]) for _ in range(n_boot))
    return pt, diffs[int(0.025 * n_boot)], diffs[int(0.975 * n_boot)]


def main():
    path = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else pathlib.Path(__file__).resolve().parent / "d5/d5_results.json"
    data = json.loads(path.read_text())
    lines = []
    lines.append(f"# Direction 5 (LoopQuant) Summary — calib={data['calib_n']} eval={data['eval_n']} elapsed_s={data['elapsed_s']:.1f} peak_GiB={data['peak_alloc_GiB']:.2f}")
    lines.append(f"eval_src_counts={data['eval_src_counts']}")
    lines.append("")

    for tag, suite in data["suites"].items():
        lines.append(f"## Suite: {tag} (R={suite['passes']}, elapsed={suite['elapsed_s']:.1f}s)")
        lines.append(f"  Telemetry agg: {json.dumps(suite['telemetry']['aggregate'])}")
        lines.append(f"  Trajectory drift (L17 out under int8_dyn_tok): {json.dumps(suite['trajectory_drift'])}")
        lines.append("")
        lines.append("  Arm                          | KL mean | KL p95  | KL p99  | KL max  | vs dyn | flip%  | dNLL")
        lines.append("  " + "-" * 96)
        dyn_kl = suite["arms"]["int8_dyn_tok"]["mean_kl"]
        for name, r in sorted(suite["arms"].items(), key=lambda kv: kv[1]["mean_kl"]):
            ratio = r["mean_kl"] / max(dyn_kl, 1e-12)
            dnll = r["mean_nll_q"] - r["mean_nll_ref"]
            lines.append(
                f"  {name:<28} | {r['mean_kl']:>7.5f} | {r['p95_kl']:>7.5f} | {r['p99_kl']:>7.5f} | {r['max_kl']:>7.4f} | {ratio:>5.2f}x | {r['flip_rate']*100:>5.2f}% | {dnll:+.5f}"
            )
        lines.append("")
        lines.append("  Paired Sequence-Clustered Bootstrap (10,000x, 95% CI) on KL mean:")
        pairs = [
            ("int8_static_per_pass_ptq", "int8_static_shared_ptq"),
            ("int8_dyn_clip_per_pass", "int8_dyn_tok"),
            ("had128_dyn_tok", "int8_dyn_tok"),
            ("had128_dyn_g128", "int8_dyn_tok"),
            ("had128_dyn_g128", "had128_dyn_tok"),
            ("had128_dyn_clip_per_pass", "had128_dyn_tok"),
            ("int8_dyn_protect_p1", "int8_dyn_tok"),
            ("int8_dyn_protect_pLast", "int8_dyn_tok"),
            ("int8_dyn_protect_o", "int8_dyn_tok"),
            ("int8_dyn_protect_o_p1", "int8_dyn_tok"),
            ("had128_dyn_protect_o", "int8_dyn_tok"),
            ("had128_dyn_g128_protect_o", "int8_dyn_tok"),
            ("had128_dyn_g128_protect_o_p1", "int8_dyn_tok"),
            ("had128_dyn_protect_p1", "int8_dyn_tok"),
        ]
        for a, b in pairs:
            if a in suite["arms"] and b in suite["arms"]:
                pt, lo, hi = paired_boot(suite["arms"][a]["per_seq"], suite["arms"][b]["per_seq"], seq_mean_kl)
                sig = " *" if (lo > 0 or hi < 0) else ""
                lines.append(f"    {a:<26} - {b:<26} = {pt:+.5f} [{lo:+.5f}, {hi:+.5f}]{sig}")
        lines.append("")

        # Top 5 worst cross-pass drift sites
        xps = [(k.replace("|xpass", ""), v["p999_ratio_last_to_p1"], v["ch_energy_cos_1_last"])
               for k, v in suite["telemetry"]["per_site_pass"].items() if k.endswith("|xpass")]
        xps.sort(key=lambda t: t[1], reverse=True)
        lines.append("  Top-5 highest p99.9(p_last / p1) drift sites: " + ", ".join(f"{k}({r:.2f}x, cos={c:.3f})" for k, r, c in xps[:5]))
        lines.append("  Bottom-5 lowest ch_energy_cos(p1, p_last): " + ", ".join(f"{k}(cos={c:.3f}, {r:.2f}x)" for k, r, c in sorted(xps, key=lambda t: t[2])[:5]))
        lines.append("")

    txt = "\n".join(lines) + "\n"
    out = path.parent / "d5_summary.txt"
    out.write_text(txt)
    print(txt)


if __name__ == "__main__":
    main()

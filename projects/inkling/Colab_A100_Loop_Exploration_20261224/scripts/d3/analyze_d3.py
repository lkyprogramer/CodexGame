#!/usr/bin/env python3
"""Statistical analysis of Direction 3 (Short Core + Bounded-Write Workspace, 10,000x paired bootstrap)."""
import json
import pathlib
import random
import statistics
import sys


def paired_boot(vals_a, vals_b, n_boot=10000, seed=4090):
    assert len(vals_a) == len(vals_b)
    n = len(vals_a)
    pt = (sum(vals_a) - sum(vals_b)) / n
    rng = random.Random(seed)
    diffs = sorted(sum(vals_a[j] - vals_b[j] for j in (rng.randrange(n) for _ in range(n))) / n for _ in range(n_boot))
    return pt, diffs[int(0.025 * n_boot)], diffs[int(0.975 * n_boot)]


def main():
    path = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else pathlib.Path(__file__).resolve().parent / "d3/d3_results.json"
    data = json.loads(path.read_text())
    arms = data["arms"]
    order = ["stock_zs", "nonloop_24", "param_matched_res", "compute_matched_twin_28", "short_core_4_indep", "short_core_8_indep", "short_core_4_bounded_write"]

    lines = []
    lines.append(f"# Direction 3 Summary (Qwen3.5-2B-Base, evalset n=400, elapsed_s={data.get('elapsed_s', 0):.1f})")
    lines.append("")
    lines.append("Arm                        | Params     | Ep | TrainS | ms/it | PeakG | ALL    | InDep  | Extrap | F1.p   | F1.r   | F2     | F3     | NEG    | NLL")
    lines.append("-" * 138)
    for nm in order:
        if nm not in arms:
            continue
        a = arms[nm]
        s = a["test"]["summary"]
        lines.append(
            f"{nm:<26} | {a['trainable_params']:>10,} | {a['best_epoch']:>2} | {a['train_s']:>6.1f} | {a['test']['ms_per_item']:>5.1f} | {a['peak_GiB']:>5.2f} | "
            f"{s['ALL']['pass_rate']:>6.3f} | {s['in_depth']['pass_rate']:>6.3f} | {s['extrap']['pass_rate']:>6.3f} | "
            f"{s['F1.perm']['pass_rate']:>6.3f} | {s['F1.reg']['pass_rate']:>6.3f} | {s['F2']['pass_rate']:>6.3f} | "
            f"{s['F3']['pass_rate']:>6.3f} | {s['NEG']['pass_rate']:>6.3f} | {s['ALL']['mean_nll']:>5.3f}"
        )

    lines.append("")
    lines.append("## Causal State-Usage Interventions (Looped Arms)")
    for nm in ("short_core_4_indep", "short_core_8_indep", "short_core_4_bounded_write"):
        if nm not in arms:
            continue
        a = arms[nm]
        norm = a["test"]["summary"]
        lines.append(f"  {nm}: normal ALL={norm['ALL']['pass_rate']:.4f} (in={norm['in_depth']['pass_rate']:.4f}, ex={norm['extrap']['pass_rate']:.4f}, nll={norm['ALL']['mean_nll']:.4f})")
        for iv in ("mismatch_state", "zero_p2"):
            if iv in a.get("interventions", {}):
                s = a["interventions"][iv]["summary"]
                lines.append(f"    {iv:<14}: ALL={s['ALL']['pass_rate']:.4f} (in={s['in_depth']['pass_rate']:.4f}, ex={s['extrap']['pass_rate']:.4f}, nll={s['ALL']['mean_nll']:.4f})")

    lines.append("")
    lines.append("## Paired Item-Level Bootstrap (10,000x, 95% CI) on Pass Rate")
    pairs = [
        ("short_core_4_indep", "nonloop_24"),
        ("short_core_4_indep", "param_matched_res"),
        ("short_core_4_indep", "compute_matched_twin_28"),
        ("short_core_8_indep", "nonloop_24"),
        ("short_core_8_indep", "compute_matched_twin_28"),
        ("short_core_4_bounded_write", "nonloop_24"),
        ("short_core_4_bounded_write", "compute_matched_twin_28"),
        ("short_core_4_bounded_write", "short_core_4_indep"),
        ("compute_matched_twin_28", "nonloop_24"),
    ]
    for sl in ("ALL", "in_depth", "extrap"):
        lines.append(f"### Slice: {sl}")
        for a_nm, b_nm in pairs:
            if a_nm not in arms or b_nm not in arms:
                continue
            ia = arms[a_nm]["test"]["per_item"]
            ib = arms[b_nm]["test"]["per_item"]
            filt = (lambda x: True) if sl == "ALL" else ((lambda x: not x["extrap"]) if sl == "in_depth" else (lambda x: x["extrap"]))
            va = [1.0 if x["grade"] == "pass" else 0.0 for x in ia if filt(x)]
            vb = [1.0 if x["grade"] == "pass" else 0.0 for x in ib if filt(x)]
            pt, lo, hi = paired_boot(va, vb)
            sig = " *" if (lo > 0 or hi < 0) else ""
            lines.append(f"  {a_nm:<26} - {b_nm:<24} = {pt:+.4f} [{lo:+.4f}, {hi:+.4f}]{sig}")

    txt = "\n".join(lines) + "\n"
    out = path.parent / "d3_summary.txt"
    out.write_text(txt)
    print(txt)


if __name__ == "__main__":
    main()

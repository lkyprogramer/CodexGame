#!/usr/bin/env python3
"""Analyze G3a and G3b receipts on formal_dev.jsonl (Mac)."""
import gzip
import hashlib
import json
import pathlib
import random
import statistics

RUN = pathlib.Path(__file__).resolve().parent
G3_DIR = RUN / "g3"

ARMS = [
    "g3a_c22_hard",
    "g3a_c32_hard",
    "g3a_c32_kl",
    "g3b_ctrl_c22_hard",
    "g3b_ctrl_c32_hard",
    "g3b_ctrl_c32_kl",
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

    dev_items = [json.loads(ln) for ln in (RUN / "formal_dev.jsonl").read_text().splitlines() if ln.strip()]
    fams = sorted({it["family"] for it in dev_items})

    # Native baselines at matched bs=16, LPW_CHUNK=32 from G2d receipt
    g2d = load_verified(RUN / "g2_d_swap.json.gz")
    b0_nlls = g2d["swaps"]["B_with_M_ctrl"]["R2_native"]["nlls"]
    b0_exs = [bool(x) for x in g2d["swaps"]["B_with_M_ctrl"]["R2_native"]["exacts"]]
    f3_nlls = g2d["swaps"]["B_with_M_ctrl"]["R3_native"]["nlls"]
    f3_exs = [bool(x) for x in g2d["swaps"]["B_with_M_ctrl"]["R3_native"]["exacts"]]
    l_b0 = statistics.mean(b0_nlls)
    l_f3 = statistics.mean(f3_nlls)
    gap_r2_r3 = l_b0 - l_f3

    # Teachers summary
    teach = load_verified(G3_DIR / "g3_teachers_B.json.gz")
    gate = json.loads((G3_DIR / "g3_gate_report.json").read_text())

    out("=== G3-0 Teachers (B on formal_train.jsonl) ===")
    trows = teach["rows"]
    out(
        f"n={teach['n']} dis={teach['disagree_count']}({100*teach['disagree_count']/teach['n']:.1f}%) "
        f"L2={statistics.mean(r['R2']['gt_nll'] for r in trows):.4f} "
        f"L3={statistics.mean(r['R3']['gt_nll'] for r in trows):.4f} "
        f"Acc2={statistics.mean(r['R2']['gt_correct'] for r in trows):.3f} "
        f"Acc3={statistics.mean(r['R3']['gt_correct'] for r in trows):.3f} "
        f"elapsed={teach['elapsed_s']:.1f}s peak={teach['peak_allocated']/2**30:.2f}GiB"
    )

    out("\n=== G3-1 Gates Summary ===")
    out(f"zero_init: {gate['zero_init']}")
    out(f"r1_zero_grad: {gate['r1_zero_grad']}")
    out(f"r2_grad_fd: grad_norm={gate['r2_grad_fd']['grad_norm']:.6f} fd(2e-3)={gate['r2_grad_fd']['fd']:.6f} same_sign={gate['r2_grad_fd']['same_sign']}")
    out(f"frozen_sha_invariant: ok={gate['frozen_sha_invariant']['ok']} ({len(gate['frozen_sha_invariant']['checked'])} tensors)")
    out(f"resume_equiv: {gate['resume_equiv']}")
    tp = gate["timing_probe"]
    out(f"timing_probe: mb={tp['microbatch']} ga={tp['grad_accum']} sec/upd={tp['sec_per_update']:.2f}s peak={tp['peak_alloc_GiB']:.2f}GiB")

    # Load all arms
    loaded = {}
    for name in ARMS:
        loaded[name] = load_verified(G3_DIR / f"{name}_receipt.json.gz")

    out(f"\n=== G3 Dev Leaderboard (formal_dev.jsonl, n=64, matched bs=16, LPW_CHUNK=32) ===")
    out(f"Untrained B0 (R2): NLL={l_b0:.4f} Acc={statistics.mean(b0_exs):.3f}")
    out(f"Untrained F3 (R3): NLL={l_f3:.4f} Acc={statistics.mean(f3_exs):.3f} (gap L(B0)-L(F3) = {gap_r2_r3:+.4f})")
    out(f"\n{'arm':<19} {'best':>4} {'R2_NLL':>7} {'R2_Acc':>6} {'Gap%':>6} {'R3_NLL':>7} {'R3_Acc':>6} {'R1_8':>6} {'dL2':>6} {'time':>6} {'pkGiB':>5}")
    for name in ARMS:
        d = loaded[name]
        r2l = d["best_r2"]["mean_nll"]
        r2a = d["best_r2"]["acc"]
        r3l = d["best_r3"]["mean_nll"]
        r3a = d["best_r3"]["acc"]
        r1l = d["best_r1_8"]["mean_nll"]
        dl2 = d["best_delta_norms"]["l2_norm"]
        gap_pct = 100.0 * (l_b0 - r2l) / gap_r2_r3 if gap_r2_r3 > 0 else 0.0
        # Verify step0 matches B0 closely
        s0_diff = abs(d["step0_r2"]["mean_nll"] - l_b0)
        assert s0_diff < 1e-4, f"{name} step0 mismatch vs B0: {d['step0_r2']['mean_nll']} vs {l_b0}"
        out(
            f"{name:<19} {d['best_step']:4d} {r2l:7.4f} {r2a:6.3f} {gap_pct:+5.1f}% "
            f"{r3l:7.4f} {r3a:6.3f} {r1l:6.3f} {dl2:6.3f} {d['elapsed_s']:5.1f}s {d['peak_allocated']/2**30:5.2f}"
        )

    out("\n=== Paired Group-Clustered Bootstrap 95% CIs (10,000 samples, seed=4090) ===")
    def report_pair(label, nll_a, ex_a, nll_b, ex_b):
        gn, ga = {}, {}
        for it, na, ea, nb, eb in zip(dev_items, nll_a, ex_a, nll_b, ex_b):
            gid = it["group_id"]
            gn.setdefault(gid, []).append(na - nb)
            ga.setdefault(gid, []).append(float(ea) - float(eb))
        no, nl, nh = paired_group_bootstrap(gn)
        ao, al, ah = paired_group_bootstrap(ga)
        out(f"  {label:<32} dNLL={no:+.4f} [{nl:+.4f},{nh:+.4f}]  dAcc={ao:+.4f} [{al:+.4f},{ah:+.4f}]")

    out("vs Untrained B0 (R2):")
    for name in ARMS:
        d = loaded[name]
        report_pair(f"{name} - B0", d["best_r2"]["nlls"], d["best_r2"]["exacts"], b0_nlls, b0_exs)

    out("\nC32 vs C22 (matched scope & budget):")
    for a, b in (
        ("g3a_c32_hard", "g3a_c22_hard"),
        ("g3a_c32_kl", "g3a_c22_hard"),
        ("g3b_ctrl_c32_hard", "g3b_ctrl_c22_hard"),
        ("g3b_ctrl_c32_kl", "g3b_ctrl_c22_hard"),
        ("g3b_lora_c32_kl", "g3b_ctrl_c32_kl"),
        ("g3b_ctrl_gt_ref", "g3b_ctrl_c32_kl"),
    ):
        da, db = loaded[a], loaded[b]
        report_pair(f"{a} - {b}", da["best_r2"]["nlls"], da["best_r2"]["exacts"], db["best_r2"]["nlls"], db["best_r2"]["exacts"])

    out("\n=== Per-Family R2 Mean NLL (and Acc) ===")
    hdr = f"{'arm':<19}" + "".join(f" {f[:10]:>13}" for f in fams)
    out(hdr)
    def fam_row(label, nlls, exs):
        cells = []
        for f in fams:
            idxs = [i for i, it in enumerate(dev_items) if it["family"] == f]
            mn = statistics.mean(nlls[i] for i in idxs)
            ma = statistics.mean(exs[i] for i in idxs)
            cells.append(f" {mn:6.3f}({ma:.2f})")
        out(f"{label:<19}" + "".join(cells))
    fam_row("B0 (untrained R2)", b0_nlls, b0_exs)
    fam_row("F3 (untrained R3)", f3_nlls, f3_exs)
    for name in ARMS:
        d = loaded[name]
        fam_row(name, d["best_r2"]["nlls"], d["best_r2"]["exacts"])

    out("\n=== Training Curves (dev R2 NLL at eval checkpoints) ===")
    for name in ARMS:
        d = loaded[name]
        pts = [f"s{r['step']}={r['dev_r2_nll']:.4f}({r['dev_r2_acc']:.3f})" for r in d["history"] if "dev_r2_nll" in r]
        out(f"  {name:<19}: " + " -> ".join(pts))

    text = "\n".join(lines) + "\n"
    (RUN / "g3_dev_summary.txt").write_text(text)
    print(text, end="")


if __name__ == "__main__":
    main()

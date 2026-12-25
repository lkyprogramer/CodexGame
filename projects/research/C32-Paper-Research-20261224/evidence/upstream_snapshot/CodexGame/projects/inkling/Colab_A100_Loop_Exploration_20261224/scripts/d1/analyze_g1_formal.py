#!/usr/bin/env python3
"""Analyze formal G1 results for B and M on Mac."""
import gzip
import hashlib
import json
import pathlib
import random
import statistics
import sys

RUN = pathlib.Path(__file__).resolve().parent


def load_verified(name: str):
    p = RUN / name
    data = p.read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    exp = (RUN / (name + ".sha256")).read_text().strip()
    assert sha == exp, f"SHA mismatch for {name}"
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
    lo = boots[int(0.025 * n_boot)]
    hi = boots[int(0.975 * n_boot)]
    return obs, lo, hi


def summarize_model(label, d, pilot_ref):
    # Verify pilot_switch_check matches exact G1 pilot receipts!
    for r in ("3", "2"):
        got = d["pilot_check"][r]
        ref = [x["nll"] for x in pilot_ref[r]["rows"][:2]]
        max_diff = max(abs(a - b) for x, y in zip(got, ref) for a, b in zip(x, y))
        print(f"PILOT_SWITCH_DIFF {label} R{r}: max_abs_nll={max_diff:.6g}")

    res = d["results"]
    by_r = {r: {x["case_id"]: x for x in res[r]} for r in ("1", "2", "3")}
    ids = sorted(by_r["3"].keys())
    fams = sorted({by_r["3"][i]["family"] for i in ids})

    print(f"\n=== Model {label} (rev {d['revision'][:8]}, n={len(ids)}, load={d['load_s']:.1f}s, score={d['score_s']:.1f}s, peak={d['peak_allocated']/2**30:.2f}GiB) ===")
    print(f"{'family':<13} {'L1':>6} {'L2':>6} {'L3':>6} {'G(L2-L3) [95%CI]':>24} {'Acc1':>6} {'Acc2':>6} {'Acc3':>6} {'Fix':>4} {'Brk':>4} {'KL32':>7} {'cos<0%':>7} {'cosMed':>7}")
    for fam in fams + ["ALL"]:
        fids = ids if fam == "ALL" else [i for i in ids if by_r["3"][i]["family"] == fam]
        l1 = statistics.mean(by_r["1"][i]["mean_nll"] for i in fids)
        l2 = statistics.mean(by_r["2"][i]["mean_nll"] for i in fids)
        l3 = statistics.mean(by_r["3"][i]["mean_nll"] for i in fids)
        gmap = {}
        for i in fids:
            gid = by_r["3"][i]["group_id"]
            gmap.setdefault(gid, []).append(by_r["2"][i]["mean_nll"] - by_r["3"][i]["mean_nll"])
        g_obs, g_lo, g_hi = paired_group_bootstrap(gmap)
        a1 = statistics.mean(by_r["1"][i]["greedy_exact_match"] for i in fids)
        a2 = statistics.mean(by_r["2"][i]["greedy_exact_match"] for i in fids)
        a3 = statistics.mean(by_r["3"][i]["greedy_exact_match"] for i in fids)
        fix = sum((not by_r["2"][i]["greedy_exact_match"]) and by_r["3"][i]["greedy_exact_match"] for i in fids)
        brk = sum(by_r["2"][i]["greedy_exact_match"] and (not by_r["3"][i]["greedy_exact_match"]) for i in fids)
        kl32 = statistics.mean(statistics.mean(by_r["2"][i]["kl_from_r3"]) for i in fids)
        cos_all = [c for i in fids for c in by_r["3"][i]["cos_d21_d32"]]
        cos_neg = 100.0 * sum(c < 0 for c in cos_all) / len(cos_all)
        cos_med = statistics.median(cos_all)
        print(f"{fam:<13} {l1:6.3f} {l2:6.3f} {l3:6.3f} {g_obs:+6.3f} [{g_lo:+6.3f},{g_hi:+6.3f}] {a1:6.3f} {a2:6.3f} {a3:6.3f} {fix:4d} {brk:4d} {kl32:7.4f} {cos_neg:6.1f}% {cos_med:+7.3f}")
    return by_r


def main():
    dB = load_verified("g1_formal_B.json.gz")
    dM = load_verified("g1_formal_M.json.gz")
    refB = {r: json.loads(gzip.decompress((RUN / f"B{r}.json.gz").read_bytes())) for r in ("3", "2")}
    refM = {r: json.loads(gzip.decompress((RUN / f"M{r}.json.gz").read_bytes())) for r in ("3", "2")}
    byB = summarize_model("B", dB, refB)
    byM = summarize_model("M", dM, refM)

    # G(M) - G(B)
    ids = sorted(byB["3"].keys())
    diff_map = {}
    for i in ids:
        gid = byB["3"][i]["group_id"]
        gB = byB["2"][i]["mean_nll"] - byB["3"][i]["mean_nll"]
        gM = byM["2"][i]["mean_nll"] - byM["3"][i]["mean_nll"]
        diff_map.setdefault(gid, []).append(gM - gB)
    obs, lo, hi = paired_group_bootstrap(diff_map)
    print(f"\nG(M) - G(B) ALL: {obs:+.4f} [{lo:+.4f}, {hi:+.4f}]")

    for label, byR in (("B", byB), ("M", byM)):
        amap = {}
        for i in ids:
            gid = byR["3"][i]["group_id"]
            amap.setdefault(gid, []).append(
                float(byR["3"][i]["greedy_exact_match"]) - float(byR["2"][i]["greedy_exact_match"])
            )
        ao, al, ah = paired_group_bootstrap(amap)
        print(f"Acc(R3)-Acc(R2) {label}: {ao:+.4f} [{al:+.4f}, {ah:+.4f}]")

    # Save concise label file for G2b breakdown
    labels = {}
    for label, byR in (("B", byB), ("M", byM)):
        labels[label] = {}
        for i in ids:
            r2 = byR["2"][i]["greedy_exact_match"]
            r3 = byR["3"][i]["greedy_exact_match"]
            cat = "fixed" if (not r2 and r3) else "broken" if (r2 and not r3) else ("both_ok" if r3 else "both_err")
            labels[label][i] = cat
    (RUN / "g1_formal_labels.json").write_text(json.dumps(labels, sort_keys=True, indent=2) + "\n")
    print("WROTE g1_formal_labels.json")


if __name__ == "__main__":
    main()

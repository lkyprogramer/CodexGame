#!/usr/bin/env python3
"""T52 LPW07 H1 confirmation, verdict (lpw07_contract.json), committed before the sealed set is opened.
usage: lpw07_eval.py sum EVAL_DIR TRAIN_DIR      gates, per-seed and pooled statistics, the frozen verdict (exit 0 when valid)

Models: B0 and S11 / W31 with seeds 1-3 (TRAIN_DIR/<arm>-s<seed>). Runs: EVAL_DIR/<model>_r<R>/scored_r<R>.jsonl on the
768 sealed problems at R_E 3 (primary) and 1 (secondary), B0_rep_r3 (first 8 problems per family, tokens identical).
Primary (R_E 3): per problem D = sum over seeds of W31 - S11 (integer in -3..3) and E = sum over seeds of W31 - 3 B0;
the effects are mean(D) / 3 and mean(E) / 3 with a group-cluster bootstrap 95% CI (groups: code signature or template,
10,000 resamples) and a one-sided sign-flip p. CONFIRMED: both CI lower bounds > 0 (LPW v1 10.2); NO_BENEFIT otherwise.
FAIL: a training or sidecar gate failed or the B0 repeat differs. INVALID: missing or malformed runs."""
import importlib.util
import json
import statistics
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SEEDS = (1, 2, 3)
ARMS = ("S11", "W31")
MODELS = ("B0",) + tuple(f"{a}s{s}" for s in SEEDS for a in ARMS)
N, REP, FAMS = 768, 32, ("code", "math", "struct", "retr")
SEAL = json.loads((HERE / "lpw07_seal.json").read_text())["build"]["sha256"]


def _lpw03():
    spec = importlib.util.spec_from_file_location("lpw03_eval", HERE / "lpw03_eval.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


E3 = _lpw03()
load, signflip_p, cluster_ci = E3.load, E3.signflip_p, E3.cluster_ci


def effect(d, groups, scale):
    lo, hi = cluster_ci(d, groups)
    return statistics.mean(d) / scale, signflip_p(d), lo / scale, hi / scale, sum(1 for x in d if x)


def fmt(name, e):
    m, p, lo, hi, nz = e
    return f"{name}: {100 * m:+.2f} pp, one-sided sign-flip p {p:.4f}, group bootstrap 95% CI [{100 * lo:+.2f}, {100 * hi:+.2f}] pp, nonzero {nz}"


def summary(ev, train):
    ev, train = Path(ev), Path(train)
    lines, fails, bad = [], [], []
    for s in SEEDS:
        for a in ARMS:
            f = train / f"{a}-s{s}" / "summary.json"
            x = json.loads(f.read_text()) if f.is_file() else None
            if x is None:
                bad.append(f"training summary of {a}-s{s} missing")
            elif x["fails"]:
                fails.append(f"training {a}-s{s}: {x['fails']}")
            else:
                lines.append(f"training {a}-s{s}: {x['steps_done']} steps, {x['samples']} samples, {x['tokens']} tokens, {x['train_s']:.0f} s; dev NLL R1-traj "
                             f"{x['dev_nll_before']['dev_R1_traj']:.4f} -> {x['dev_nll_after']['dev_R1_traj']:.4f}, R3-traj {x['dev_nll_before']['dev_R3_traj']:.4f} -> {x['dev_nll_after']['dev_R3_traj']:.4f}")
    gates = (ev / "gates.txt").read_text() if (ev / "gates.txt").is_file() else ""
    for g in ("goldcheck: ", "zero R1: ", "zero R3: ", "t45 rc=", "fidelity: ", "visible: "):
        line = next((l for l in gates.splitlines() if l.startswith(g)), None)
        if line is None:
            bad.append(f"gate line {g!r} missing")
            continue
        lines.append(line)
        ok = line.endswith("-> PASS") if g in ("goldcheck: ", "fidelity: ", "visible: ") else (line == "t45 rc=0" if g == "t45 rc=" else line.endswith(", 0 differ"))
        if not ok:
            fails.append(line)
    res = {}
    for m in MODELS:
        for r in (1, 3):
            recs = load(ev / f"{m}_r{r}" / f"scored_r{r}.jsonl")
            good = len(recs) == N and len({x["problem_id"] for x in recs}) == N and all(x["prompt_ids_equal_engine"] and x["build_sha256"] == SEAL for x in recs)
            if not good:
                bad.append(f"{m} R{r}: {len(recs)} records (want {N} distinct sealed problems, prompt ids equal)")
                continue
            res[(m, r)] = {x["problem_id"]: x for x in recs}
    if len({tuple(sorted(v)) for v in res.values()}) > 1:
        bad.append("runs cover different problem ids")
    rep = load(ev / "B0_rep_r3" / "scored_r3.jsonl")
    if ("B0", 3) in res:
        same = len(rep) == REP and all(x["problem_id"] in res[("B0", 3)] and x["output_token_ids"] == res[("B0", 3)][x["problem_id"]]["output_token_ids"] for x in rep)
        if same:
            lines.append(f"B0 R3 repeat on {REP} sealed problems: tokens identical")
        else:
            fails.append(f"B0 R3 repeat: {len(rep)} records, tokens identical to the first run: False (INVESTIGATE)")
    if bad:
        print("\n".join(lines + ["INVALID: " + b for b in bad] + ["LPW07 H1 verdict: INVALID"]))
        return 1
    ids = sorted(res[("B0", 3)])
    fam = {i: res[("B0", 3)][i]["family"] for i in ids}
    grp = [res[("B0", 3)][i]["group_id"] for i in ids]
    sc = {k: [int(v[i]["score"]) for i in ids] for k, v in res.items()}
    prim = {}
    for r in (3, 1):
        tag = "primary" if r == 3 else "secondary"
        lines.append(f"R_E {r} ({tag}): pass rate " + ", ".join(f"{m} {statistics.mean(sc[(m, r)]):.4f}" for m in MODELS))
        for f in FAMS:
            lines.append(f"  {f}: " + ", ".join(f"{m} {statistics.mean([x for x, i in zip(sc[(m, r)], ids) if fam[i] == f]):.3f}" for m in MODELS))
        pos = 0
        for s in SEEDS:
            w, s_ = sc[(f"W31s{s}", r)], sc[(f"S11s{s}", r)]
            d = [x - y for x, y in zip(w, s_)]
            e = effect(d, grp, 1)
            pos += e[0] > 0
            rp = {a: (sum(x > y for x, y in zip(sc[(f"{a}s{s}", r)], sc[("B0", r)])), sum(x < y for x, y in zip(sc[(f"{a}s{s}", r)], sc[("B0", r)]))) for a in ARMS}
            lines.append("  " + fmt(f"seed {s} W31 - S11", e) + f"; repairs / breaks vs B0: S11 {rp['S11'][0]} / {rp['S11'][1]}, W31 {rp['W31'][0]} / {rp['W31'][1]}")
        D = [sum(sc[(f"W31s{s}", r)][k] - sc[(f"S11s{s}", r)][k] for s in SEEDS) for k in range(N)]
        Eb = [sum(sc[(f"W31s{s}", r)][k] for s in SEEDS) - 3 * sc[("B0", r)][k] for k in range(N)]
        eD, eE = effect(D, grp, 3), effect(Eb, grp, 3)
        lines.append("  " + fmt("pooled W31 - S11 (3 seeds)", eD) + f"; seeds with W31 > S11: {pos} / 3")
        lines.append("  " + fmt("pooled W31 - B0 (3 seeds)", eE))
        prim[r] = (eD, eE)
    if fails:
        print("\n".join(lines + ["FAIL: " + f for f in fails] + ["LPW07 H1 verdict: FAIL"]))
        return 1
    eD, eE = prim[3]
    v = "CONFIRMED" if eD[2] > 0 and eE[2] > 0 else "NO_BENEFIT"
    lines.append(f"primary (R_E 3, pooled): W31 - S11 CI lower bound {100 * eD[2]:+.2f} pp (gate > 0), W31 - B0 CI lower bound {100 * eE[2]:+.2f} pp (gate > 0)")
    print("\n".join(lines + [f"LPW07 H1 verdict: {v}"]))
    return 0


def main():
    a = sys.argv[1:]
    if a[:1] == ["sum"] and len(a) == 3:
        return summary(a[1], a[2])
    sys.exit(__doc__)


if __name__ == "__main__":
    sys.exit(main())

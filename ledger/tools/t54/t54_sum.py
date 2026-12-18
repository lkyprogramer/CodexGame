"""T54 summary: validate the run against its raw files, then apply the frozen gate.

usage: t54_sum.py RUN_DIR CONTRACT
Prints the checks, the metrics and one line "T54 verdict: PASS | NO_BENEFIT | INVALID (...)".
Exit 0 for PASS or NO_BENEFIT, 1 for INVALID.
"""
import gzip
import importlib.util
import json
import math
import sys
from pathlib import Path

_spec = importlib.util.spec_from_file_location("t54_lib", Path(__file__).with_name("t54_lib.py"))
lib = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lib)


def mean(xs):
    xs = list(xs)
    return sum(xs) / len(xs) if xs else float("nan")


def spec_tokens(path):
    for line in path.read_text().splitlines():
        if line.startswith("spec tokens: ["):
            return [int(t) for t in line[len("spec tokens: ["):-1].split(",")]
    return None


def load(run, contract):
    """Cases and records after the structural checks; problems go to the returned list."""
    bad = []
    num = contract["numbers"]
    k, n = contract["draft"]["k"], contract["generate_tokens"]
    settings = {s["id"]: s for s in contract["settings"]}
    groups = [g for fam in ("chat", "tool", "long") for g in contract["groups"][fam]["names"]]
    family = {g: fam for fam in ("chat", "tool", "long") for g in contract["groups"][fam]["names"]}
    planned = [f"{g}_{s}" for g in groups for s in settings]
    cases = json.loads((run / "cases.json").read_text())["cases"]
    names = [c["name"] for c in cases]
    if sorted(names) != sorted(planned):
        bad.append(f"cases.json holds {len(names)} cases, {len(set(names))} distinct; planned {len(planned)}: missing {sorted(set(planned) - set(names))[:6]}, extra {sorted(set(names) - set(planned))[:6]}")
    by = {}
    for c in cases:
        st = settings.get(c["setting"])
        if c["name"] != f"{c['group']}_{c['setting']}" or st is None or family.get(c["group"]) != c["family"]:
            bad.append(f"{c['name']}: name, group, family or setting inconsistent")
            continue
        if (c["T"], c["top_p"], c["seed"]) != (st["temperature"], st["top_p"], contract["seed"]):
            bad.append(f"{c['name']}: sampling ({c['T']}, {c['top_p']}, {c['seed']}) differs from the contract")
        if len(c["gen"]) != n:
            bad.append(f"{c['name']}: {len(c['gen'])} generated tokens, expected {n}")
        raw = run / "gen" / f"{c['name']}.txt"
        if not raw.exists() or spec_tokens(raw) != c["gen"]:
            bad.append(f"{c['name']}: generated tokens do not match {raw.name}")
        stop = next((i for i, t in enumerate(c["gen"]) if t in set(contract["stop_tokens"])), None)
        lend = c["prompt_len"] + n - k - 1 if stop is None else min(c["prompt_len"] + stop, c["prompt_len"] + n - k - 1)
        if (c["stop"], c["lend"]) != (stop, lend):
            bad.append(f"{c['name']}: stop / last length disagree with the tokens")
        by[c["name"]] = dict(c, rounds=[])
    seen = set()
    for g in groups:
        path = run / "compact" / f"{g}.jsonl.gz"
        if not path.exists():
            if any(by.get(f"{g}_{s}", {}).get("skipped") is None for s in settings):
                bad.append(f"{g}: no compact records")
            continue
        with gzip.open(path, "rt") as f:
            for line in f:
                r = json.loads(line)
                key = (r["case"], r["pos"])
                if r["case"] not in by or not r["case"].startswith(g + "_") or key in seen:
                    bad.append(f"{g}: unexpected or repeated round {key}")
                    continue
                seen.add(key)
                by[r["case"]]["rounds"].append(r)
    for c in by.values():
        rs, l0, gen = c["rounds"], c["prompt_len"], c["gen"]
        at = l0
        for r in rs:
            p, cnt, d = r["pos"], r["c"], r["d"]
            ok = p == at and 1 <= cnt <= k + 1 and len(d) == k and p + 1 - l0 < len(gen) and r["tok"] == gen[p + 1 - l0]
            ok = ok and len(r["cand"]) == len(r["score"]) == len(r["p"]) == len(r["g"]) == 16 and len(r["pd"]) == k
            if ok:
                acc = gen[p + 1 - l0:p + cnt - l0]
                ok = d[:cnt - 1] == acc and (cnt == k + 1 or p + cnt - l0 >= len(gen) or d[cnt - 1] != gen[p + cnt - l0])
            if not ok:
                bad.append(f"{c['name']}: round at {p} does not follow the generated path")
                break
            at = p + cnt
        else:
            if rs and (at < c["lend"] or rs[-1]["pos"] >= c["lend"]):
                bad.append(f"{c['name']}: rounds end at {at}, last length {c['lend']}")
        c["valid"] = len(rs) >= num["min_rounds"]
    return by, groups, family, bad


def controls(by, contract):
    num, bad, lines = contract["numbers"], [], []
    pooled = [0, 0, 0, 0, 0]
    for c in by.values():
        rs = c["rounds"]
        if not rs:
            continue
        sel, s42 = mean(r["sel"] for r in rs), mean(r["s42"] for r in rs)
        if sel < num["sel_min"]:
            bad.append(f"{c['name']}: selector replay {sel:.3f} < {num['sel_min']}")
        if s42 < num["samp_min"]:
            bad.append(f"{c['name']}: sampler replay {s42:.3f} < {num['samp_min']}")
        pooled[0] += len(rs)
        pooled[1] += sum(r["s42"] for r in rs)
        pooled[2] += sum(r["s43"] for r in rs)
        pooled[3] += sum(r["selw"] is True for r in rs)
        pooled[4] += sum(r["selw"] is not None for r in rs)
    if pooled[0]:
        a, b = pooled[1] / pooled[0], pooled[2] / pooled[0]
        w = pooled[3] / pooled[4] if pooled[4] else float("nan")
        lines.append(f"controls: sampler seed {contract['seed']} {a:.4f}, seed {contract['control_seed']} {b:.4f}; wrong-predecessor chance replay {w:.4f} over {pooled[4]} rounds")
        if not b <= a - num["seed_gap"]:
            bad.append(f"negative sampler control: seed {contract['control_seed']} matches {b:.4f}, seed {contract['seed']} {a:.4f}")
        if not w <= num["selw_max"]:
            bad.append(f"negative selector control: wrong predecessor reproduces {w:.4f} > {num['selw_max']}")
    return bad, lines


def round_metrics(r, temp, grid):
    """C1, C1K(rho) and C2(rho) at the first position of one round."""
    p, pout = r["p"], r["pout"]
    c1 = r["pd"][0]
    k1, k2, kr = [], [], []
    for rho in grid:
        q = lib.softmax(r["score"], rho * temp)
        k1.append(lib.shared_gumbel_match(p, q, pout))
        k2.append(lib.min_overlap(p, q))
        keys = [s / (rho * temp) + g for s, g in zip(r["score"], r["g"])]
        kr.append(r["cand"][lib.first_argmax(keys)] == r["tok"])
    return c1, k1, k2, kr


def main():
    run, contract = Path(sys.argv[1]), json.loads(Path(sys.argv[2]).read_text())
    num, grid = contract["numbers"], contract["grid_rho"]
    by, groups, family, bad = load(run, contract)
    cbad, out = controls(by, contract)
    bad += cbad
    k = contract["draft"]["k"]
    for c in by.values():
        for r in c["rounds"]:
            r["m"] = round_metrics(r, c["T"], grid)
            if r["d"][0] in r["cand"] and abs(r["p"][r["cand"].index(r["d"][0])] - r["pd"][0]) > 1e-6 * max(1.0, r["pd"][0]):
                bad.append(f"{c['name']} {r['pos']}: p(d1) differs between the candidate list and the drafted prefix")
                break
    # Group values: mean over valid settings of the per-round means.
    gv = {}
    for g in groups:
        cs = [c for c in by.values() if c["group"] == g and c.get("valid")]
        if not cs:
            continue
        gv[g] = {
            "c1": mean(mean(r["m"][0] for r in c["rounds"]) for c in cs),
            "k": [mean(mean(r["m"][1][i] for r in c["rounds"]) for c in cs) for i in range(len(grid))],
            "c2": [mean(mean(r["m"][2][i] for r in c["rounds"]) for c in cs) for i in range(len(grid))],
        }
    out.append(f"groups with a valid setting: {len(gv)} of {len(groups)}; short cases: {sorted(c['name'] for c in by.values() if not c.get('valid'))}")
    if len(gv) < num["min_groups"]:
        bad.append(f"only {len(gv)} groups remain (< {num['min_groups']})")
    names = sorted(gv)
    fold = {g: i % 2 for i, g in enumerate(names)}
    pick = {}
    for f in (0, 1):
        other = [g for g in names if fold[g] != f]
        vals = [mean(gv[g]["k"][i] for g in other) for i in range(len(grid))]
        pick[f] = max(range(len(grid)), key=lambda i: (vals[i], -i)) if other else 0
    oof = {g: gv[g]["k"][pick[fold[g]]] for g in names}
    a1, ak = mean(gv[g]["c1"] for g in names), mean(oof[g] for g in names)
    wins = sum(oof[g] > gv[g]["c1"] for g in names)
    need = math.ceil(len(names) * num["pass_share"][0] / num["pass_share"][1])
    insample = [mean(gv[g]["k"][i] for g in names) for i in range(len(grid))]
    c2s = [mean(gv[g]["c2"][i] for g in names) for i in range(len(grid))]
    out.append(f"rho chosen: fold 0 uses {grid[pick[0]]} (picked on fold 1), fold 1 uses {grid[pick[1]]}")
    out.append(f"Lpos (group means): C1 {a1:.4f}; C1K cross-fitted {ak:.4f} ({ak / a1:.3f}x); groups with C1K > C1: {wins} / {len(names)} (need {need})")
    out.append("in-sample C1K by rho: " + ", ".join(f"{r}: {v:.4f}" for r, v in zip(grid, insample)))
    out.append("C2 by rho (reported): " + ", ".join(f"{r}: {v:.4f}" for r, v in zip(grid, c2s)))
    for g in names:
        out.append(f"  {g:7s} {family[g]:5s} C1 {gv[g]['c1']:.4f}  C1K(oof rho {grid[pick[fold[g]]]}) {oof[g]:.4f}  C2(best) {max(gv[g]['c2']):.4f}")
    # Reported strata at the in-sample best rho.
    best = max(range(len(grid)), key=lambda i: (insample[i], -i))
    out.append(f"strata at in-sample rho {grid[best]}, every case with rounds (short cases are reported here but not gated) (setting, family, channel: rounds, C1, C1K, C2, realized C1 / C1K, greedy hit, mass outside top 16, survival 1..{k}, tokens per verify expected / realized, round ms)")
    strata = {}
    for c in by.values():
        if not c["rounds"]:
            continue
        ch = lib.channels(c["gen"], raw=c["family"] == "long")
        ms = {}
        logp = run / "gen" / f"{c['name']}.rounds.jsonl"
        if logp.exists():
            for line in logp.read_text().splitlines():
                o = json.loads(line)
                ms[o["pos"]] = (o["acc"], o["ms"])
        for r in c["rounds"]:
            key = (c["setting"], c["family"], ch[r["pos"] + 1 - c["prompt_len"]])
            s = strata.setdefault(key, [])
            surv, acc = [], 1.0
            for v in r["pd"]:
                acc *= v
                surv.append(acc)
            g = ms.get(r["pos"])
            s.append((r["m"][0], r["m"][1][best], r["m"][2][best], r["d"][0] == r["tok"], r["m"][3][best], r["d"][0] == r["am"], r["pout"], surv, r["c"],
                      g[1] if g else None, g is not None and g[0] == r["c"] - 1))
    replay = [x[10] for s in strata.values() for x in s]
    out.append(f"replay: {mean(replay):.4f} of {len(replay)} dump rounds have the generation log's position and acceptance")
    for key in sorted(strata):
        s = strata[key]
        sv = [mean(x[7][j] for x in s) for j in range(k)]
        msv = [x[9] for x in s if x[9] is not None]
        out.append(f"  {key[0]} {key[1]:5s} {key[2]:8s} {len(s):5d}  {mean(x[0] for x in s):.3f} {mean(x[1] for x in s):.3f} {mean(x[2] for x in s):.3f}  "
                   f"{mean(x[3] for x in s):.3f}/{mean(x[4] for x in s):.3f}  {mean(x[5] for x in s):.3f}  {mean(x[6] for x in s):.4f}  "
                   + " ".join(f"{v:.2f}" for v in sv) + f"  {1 + sum(sv):.2f}/{mean(x[8] for x in s):.2f}  {mean(msv) if msv else float('nan'):.2f}")
    print("\n".join(out))
    if bad:
        for b in bad[:40]:
            print("INVALID:", b)
        print(f"T54 verdict: INVALID ({len(bad)} problems)")
        return 1
    verdict = "PASS" if ak >= num["pass_ratio"] * a1 and wins >= need else "NO_BENEFIT"
    print(f"T54 verdict: {verdict} (C1K {ak:.4f} vs {num['pass_ratio']} x C1 {a1:.4f} = {num['pass_ratio'] * a1:.4f}; {wins} / {len(names)} groups, need {need})")
    return 0


if __name__ == "__main__":
    sys.exit(main())

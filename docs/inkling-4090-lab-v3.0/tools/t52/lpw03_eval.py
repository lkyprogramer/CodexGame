#!/usr/bin/env python3
"""T52 LPW03 evaluation (lpw03_contract.json; tools v3.0.95).
usage: lpw03_eval.py zero OUT.safetensors                       zero-B sidecar (A random, B = 0, scale 2) for the identity gate
       lpw03_eval.py fidelity MODEL LORA SCORED_JSONL OUT.json   HF R3 with the LoRA, teacher-forced on engine trajectories
       lpw03_eval.py visible SCORED_JSONL GEN_SCORED_JSONL       engine D1 outputs against the teacher (D0) outputs
       lpw03_eval.py sum EVAL_DIR TRAIN_DIR                      gates and the frozen verdict (exit 0 SIGNAL / NO_BENEFIT)"""
import json
import random
import statistics
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
CORE, D, QW, R = range(6, 18), 2304, 3072, 8
TOP1_MIN, NLL_MAX, GAIN, PERM, BOOT = 0.985, 0.20, 0.02, 100000, 10000
ARMS = ("B0", "S11", "W31")


def load(path):
    return [json.loads(x) for x in Path(path).read_text().splitlines() if x.strip()] if Path(path).is_file() else []


def zero(out):
    import torch
    from safetensors.torch import save_file
    g = torch.Generator().manual_seed(20261203)
    t = {"scale": torch.tensor([2.0])}
    for i in CORE:
        t[f"core.{i}.q.A"] = torch.randn(R, D, generator=g) * 0.01
        t[f"core.{i}.q.B"] = torch.zeros(QW, R)
        t[f"core.{i}.o.A"] = torch.randn(R, QW, generator=g) * 0.01
        t[f"core.{i}.o.B"] = torch.zeros(D, R)
    save_file(t, out)
    print("zero sidecar", out, len(t), "tensors")
    return 0


def pick(recs, per_family=4):
    seen, out = {}, []
    for x in recs:
        seen[x["family"]] = seen.get(x["family"], 0) + 1
        if seen[x["family"]] <= per_family:
            out.append(x)
    return out


def fidelity(model, lora, scored, out):
    import torch
    from safetensors.torch import load_file
    import lpw_model as L
    recs = pick(load(scored))
    sd = load_file(lora)
    if float(sd["scale"][0]) != 2.0:
        sys.exit("LoRA scale is not alpha / r = 2")
    m = L.load_text_model(model, passes=3)
    L.attach_lora(m)
    with torch.no_grad():
        for i in CORE:
            at = m.model.layers[i].self_attn
            for tag, holder in (("q", at.q_proj), ("o", at.o_proj)):
                for ab in ("A", "B"):
                    p, v = getattr(holder.linear, ab), sd[f"core.{i}.{tag}.{ab}"]
                    if tuple(p.shape) != tuple(v.shape):
                        sys.exit(f"core.{i}.{tag}.{ab}: shape {tuple(v.shape)} vs {tuple(p.shape)}")
                    p.copy_(v.to(p.device))
    m.eval()
    rows = []
    for x in recs:
        ids, outp = x["prompt_token_ids"], x["output_token_ids"]
        with torch.inference_mode():
            lg = m(input_ids=torch.tensor([ids + outp], device="cuda"), use_cache=False).logits[0].float()[len(ids) - 1:len(ids) - 1 + len(outp)]
        tgt = torch.tensor(outp, device="cuda")
        lp = torch.log_softmax(lg, dim=-1)
        rows.append({"id": x["problem_id"], "n": len(outp), "top1": float((lg.argmax(-1) == tgt).float().mean()), "nll": float(-lp.gather(1, tgt[:, None]).mean())})
        print("fidelity", rows[-1], flush=True)
        torch.cuda.empty_cache()
    t1, nll = statistics.mean(r["top1"] for r in rows), statistics.mean(r["nll"] for r in rows)
    ok = len(rows) == 16 and t1 >= TOP1_MIN and nll <= NLL_MAX
    Path(out).write_text(json.dumps({"rows": rows, "top1": t1, "nll": nll, "pass": ok}, indent=1) + "\n")
    print(f"fidelity: HF B1 at R3 on {len(rows)} engine D1 trajectories: top-1 {t1:.4f} (gate >= {TOP1_MIN}), NLL {nll:.4f} (gate <= {NLL_MAX}) -> {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


def visible(scored, gen_scored):
    d1 = pick(load(scored))
    d0 = {x["problem_id"]: x for x in load(gen_scored)}
    diff = sum(x["output_token_ids"] != d0[x["problem_id"]]["output_token_ids"] for x in d1 if x["problem_id"] in d0)
    miss = sum(x["problem_id"] not in d0 for x in d1)
    ok = len(d1) == 16 and not miss and diff >= 1
    print(f"visible: D1 differs from D0 on {diff} of {len(d1)} dev problems (missing {miss}) -> {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


def signflip_p(d, n=PERM, seed=1):
    obs = sum(d)
    rng = random.Random(seed)
    nz = [x for x in d if x]
    hit = 0
    for _ in range(n):
        if sum(x if rng.random() < 0.5 else -x for x in nz) >= obs:
            hit += 1
    return (hit + 1) / (n + 1)


def cluster_ci(d, groups, n=BOOT, seed=2):
    by = {}
    for x, g in zip(d, groups):
        by.setdefault(g, []).append(x)
    keys = sorted(by)
    rng = random.Random(seed)
    means = []
    for _ in range(n):
        s = c = 0
        for _k in keys:
            v = by[keys[rng.randrange(len(keys))]]
            s += sum(v)
            c += len(v)
        means.append(s / c)
    means.sort()
    return means[int(0.025 * n)], means[int(0.975 * n) - 1]


def summary(ev, train):
    ev, train = Path(ev), Path(train)
    lines, fails, bad = [], [], []
    for arm in ("E-S11", "E-W31"):
        f = train / arm / "summary.json"
        s = json.loads(f.read_text()) if f.is_file() else None
        if s is None:
            bad.append(f"training summary of {arm} missing")
        elif s["fails"]:
            fails.append(f"training {arm}: {s['fails']}")
        else:
            lines.append(f"training {arm}: {s['steps_done']} steps, {s['samples']} samples, {s['tokens']} tokens (budget {s['budget_tokens']}), {s['train_s']:.0f} s; dev NLL R1-traj {s['dev_nll_before']['dev_R1_traj']:.4f} -> {s['dev_nll_after']['dev_R1_traj']:.4f}, R3-traj {s['dev_nll_before']['dev_R3_traj']:.4f} -> {s['dev_nll_after']['dev_R3_traj']:.4f}")
    gates = (ev / "gates.txt").read_text() if (ev / "gates.txt").is_file() else ""
    for g in ("zero R1: ", "zero R3: ", "t45 rc=", "fidelity: ", "visible: "):
        line = next((l for l in gates.splitlines() if l.startswith(g)), None)
        if line is None:
            bad.append(f"gate line {g!r} missing")
            continue
        lines.append(line)
        ok = line.endswith("-> PASS") if g in ("fidelity: ", "visible: ") else (line == "t45 rc=0" if g == "t45 rc=" else line.endswith(", 0 differ"))
        if not ok:
            fails.append(line)
    res = {}
    for arm in ARMS:
        for r in (1, 3):
            recs = load(ev / f"{arm}_r{r}" / f"scored_r{r}.jsonl")
            if len(recs) != 256 or len({x["problem_id"] for x in recs}) != 256 or not all(x["prompt_ids_equal_engine"] for x in recs):
                bad.append(f"{arm} R{r}: {len(recs)} screen records (want 256 distinct, prompt ids equal)")
                continue
            res[(arm, r)] = {x["problem_id"]: x for x in recs}
    rep = load(ev / "B0_rep_r3" / "scored_r3.jsonl")
    if len(rep) != 32 or (("B0", 3) in res and any(x["output_token_ids"] != res[("B0", 3)][x["problem_id"]]["output_token_ids"] for x in rep)):
        fails.append(f"B0 R3 repeat: {len(rep)} records, tokens identical to the first run: {('B0', 3) in res and all(x['output_token_ids'] == res[('B0', 3)][x['problem_id']]['output_token_ids'] for x in rep)} (INVESTIGATE)")
    else:
        lines.append("B0 R3 repeat on 32 screen problems: tokens identical")
    if bad:
        print("\n".join(lines + ["INVALID: " + b for b in bad] + ["LPW03 screen verdict: INVALID"]))
        return 1
    ids = sorted(res[("B0", 3)])
    fam = {i: res[("B0", 3)][i]["family"] for i in ids}
    grp = [res[("B0", 3)][i]["group_id"] for i in ids]
    sc = {k: [float(v[i]["score"]) for i in ids] for k, v in res.items()}
    for r in (1, 3):
        lines.append(f"R_E {r}: pass rate " + ", ".join(f"{a} {statistics.mean(sc[(a, r)]):.4f}" for a in ARMS) +
                     "; per family " + "; ".join(f + " " + "/".join(f"{statistics.mean([s for s, i in zip(sc[(a, r)], ids) if fam[i] == f]):.3f}" for a in ARMS) for f in ("code", "math", "struct", "retr")))
        for a in ("S11", "W31"):
            rep_, brk = sum(x > y for x, y in zip(sc[(a, r)], sc[("B0", r)])), sum(x < y for x, y in zip(sc[(a, r)], sc[("B0", r)]))
            lines.append(f"  R_E {r} {a} vs B0: repairs {rep_}, breaks {brk}")
        d = [x - y for x, y in zip(sc[("W31", r)], sc[("S11", r)])]
        lo, hi = cluster_ci(d, grp)
        lines.append(f"  R_E {r} W31 - S11: {100 * statistics.mean(d):+.2f} pp, one-sided sign-flip p {signflip_p(d):.4f}, group bootstrap 95% CI [{100 * lo:+.2f}, {100 * hi:+.2f}] pp, discordant {sum(1 for x in d if x)}")
    if fails:
        print("\n".join(lines + ["FAIL: " + f for f in fails] + ["LPW03 screen verdict: FAIL"]))
        return 1
    w_s = statistics.mean(sc[("W31", 3)]) - statistics.mean(sc[("S11", 3)])
    w_b = statistics.mean(sc[("W31", 3)]) - statistics.mean(sc[("B0", 3)])
    v = "SIGNAL" if w_s >= GAIN and w_b >= 0 else "NO_BENEFIT"
    lines.append(f"primary (R_E 3): W31 - S11 {100 * w_s:+.2f} pp (gate >= +2.00), W31 - B0 {100 * w_b:+.2f} pp (gate >= 0)")
    print("\n".join(lines + [f"LPW03 screen verdict: {v}"]))
    return 0


def main():
    a = sys.argv[1:]
    if a[:1] == ["zero"] and len(a) == 2:
        return zero(a[1])
    if a[:1] == ["fidelity"] and len(a) == 5:
        return fidelity(*a[1:])
    if a[:1] == ["visible"] and len(a) == 3:
        return visible(*a[1:])
    if a[:1] == ["sum"] and len(a) == 3:
        return summary(*a[1:])
    sys.exit(__doc__)


if __name__ == "__main__":
    sys.exit(main())

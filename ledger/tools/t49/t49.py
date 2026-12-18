#!/usr/bin/env python3
"""T49: group per-position KL (t25_kld.py's .npz) by the role / channel of the PREDICTED token.

  t49.py groups <t25 run dir> <tag> [--out F]      KL per group for every pair, candidate / control ratios
  t49.py perturb <t25 run dir> <tag> <ids file>...  offline sensitivity check (see below)

Logits at position p predict ids[p + 1]; that token's label is the group. Labels: "prompt" (index
below the prompt length), then, inside model messages, "thinking", "final" (content_text) and
"tool" (invoke / error channels); message and content markers are "control"; other messages "other".
Diagnostic only: the num-4L verdict does not read it. The .npz arrays have no target log-prob, so
CE is not computed.

perturb: labels come from real trajectories (files "ids.txt"-style, prompt length from lens.json or
"plen" beside each); the KL values are the run's pair 0 (control) and pair 3 (serve) drawn in order,
i.e. synthetic. Scaling the candidate's KL inside one group by FACTOR must push that group's
candidate / control ratio over LIMIT while the overall ratio stays under it.
"""
import argparse, glob, json, os, sys
import numpy as np

MSG = {200000: "other", 200001: "model", 200002: "other", 200003: "tool_msg"}
CH = {200004: "final", 200008: "thinking", 200022: "tool", 200024: "tool", 200049: "tool", 200057: "tool"}
END = {200006, 200010}
FACTOR, LIMIT = 4.0, 1.5


def labels(ids, plen):
    """label[i] for the token at index i (the one predicted from position i - 1)."""
    out, msg, ch = [], None, None
    for i, t in enumerate(ids):
        if t in MSG:
            msg, ch, lab = MSG[t], None, "control"
        elif t in CH:
            ch, lab = CH[t], "control"
        elif t in END:
            msg, ch, lab = None, None, "control"
        elif msg == "model" and ch in ("thinking", "final", "tool"):
            lab = ch
        else:
            lab = "other"
        out.append("prompt" if i < plen else lab)
    return np.array(out, dtype=object)


def group_of(pos, ids, plen):
    """Labels of ids[p + 1] for every position p; positions past the end are rejected."""
    lab = labels(ids, plen)
    t = np.asarray(pos) + 1
    if t.size and t.max() >= len(ids):
        raise ValueError("position %d predicts past the last token" % (t.max() - 1))
    return lab[t]


def load(run, tag):
    for f in sorted(glob.glob(os.path.join(run, tag + "[0-9]*.json")), key=lambda p: int(os.path.basename(p)[len(tag):-5])):
        name = os.path.basename(f)[:-5]
        lens = json.load(open(os.path.join(run, name, "lens.json")))
        ids = [int(x) for x in open(os.path.join(run, name, "ids.txt")).read().split()]
        if len(ids) != lens["len"]:
            raise ValueError("%s: %d ids, lens.json says %d" % (name, len(ids), lens["len"]))
        yield name, f, ids, lens["prompt_len"]


def stats(kl, agree, margin):
    return {"n": int(kl.size), "mean": float(kl.mean()), "p99": float(np.percentile(kl, 99)), "max": float(kl.max()),
            "flips_margin_ge_0.5": int((~agree & (margin >= 0.5)).sum())}


def groups(a):
    acc = {}
    for name, f, ids, plen in load(a.dir, a.tag):
        for z in sorted(glob.glob(f + ".*.npz")):
            k = z.split(".")[-2]
            d = np.load(z)
            g = group_of(d["pos"], ids, plen)
            for lab in np.unique(g):
                m = g == lab
                acc.setdefault(k, {}).setdefault(lab, []).append((d["kl"][m], d["agree"][m], d["ref_margin"][m]))
    res = {k: {lab: stats(*(np.concatenate(x) for x in zip(*v))) for lab, v in gs.items()} for k, gs in acc.items()}
    for k in ("1", "2", "3"):
        if k in res and "0" in res:
            for lab, s in res[k].items():
                ref = res["0"].get(lab)
                s["mean_ratio_to_control"] = s["mean"] / ref["mean"] if ref and ref["mean"] > 0 else None
    txt = json.dumps(res, indent=1)
    if a.out:
        open(a.out, "w").write(txt + "\n")
    print(txt)
    return 0


def perturb(a):
    run = [(np.load(f + ".0.npz")["kl"], np.load(f + ".3.npz")["kl"]) for _, f, _, _ in load(a.dir, a.tag)]
    ctrl, cand = np.concatenate([r[0] for r in run]), np.concatenate([r[1] for r in run])
    labs = []
    for path in a.ids:
        ids = [int(x) for x in open(path).read().split()]
        lj = os.path.join(os.path.dirname(path), "lens.json")
        plen = json.load(open(lj))["prompt_len"] if os.path.exists(lj) else int(open(path + ".plen").read())
        labs.append(labels(ids, plen)[1:])
    lab = np.concatenate(labs)
    n = min(lab.size, cand.size)
    lab, ctrl, cand = lab[:n], ctrl[:n], cand[:n]
    ratio = lambda c, m: float(c[m].mean() / ctrl[m].mean())
    every = np.ones(n, bool)
    sizes = {x: int((lab == x).sum()) for x in np.unique(lab)}
    rep = {"positions": n, "groups": sizes, "factor": FACTOR, "limit": LIMIT, "cases": {}}
    ok = True
    for target in [None] + [x for x in ("final", "thinking", "prompt") if sizes.get(x, 0) >= 30]:
        c = cand.copy()
        if target:
            c[lab == target] *= FACTOR
        rep["cases"][target or "none"] = {
            "overall": ratio(c, every),
            "groups": {x: ratio(c, lab == x) for x in sizes if sizes[x] >= 30}}
        g = rep["cases"][target or "none"]
        if target == "final":
            ok = ok and g["groups"]["final"] > LIMIT and g["overall"] <= LIMIT
        if target is None:
            ok = ok and g["overall"] <= LIMIT and all(v <= LIMIT for v in g["groups"].values())
        if target == "prompt" and "final" in g["groups"]:
            ok = ok and g["groups"]["final"] <= LIMIT
    rep["ok"] = bool(ok and "final" in rep["cases"])
    print(json.dumps(rep, indent=1))
    return 0 if rep["ok"] else 1


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("groups"); g.add_argument("dir"); g.add_argument("tag"); g.add_argument("--out")
    p = sub.add_parser("perturb"); p.add_argument("dir"); p.add_argument("tag"); p.add_argument("ids", nargs="+")
    a = ap.parse_args()
    return groups(a) if a.cmd == "groups" else perturb(a)


if __name__ == "__main__":
    sys.exit(main())

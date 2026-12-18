#!/usr/bin/env python3
"""Paired screening of M1 arms against a baseline, same seeds (pre-registered rule of 07 M1 / 06 section 7).

  m1_screen.py --seeds 10-17 --base 'runs/m1/v16_s*.json' --arm t37='runs/m1/v16_t37_s*.json' \
      --arm stateless='...' [--vary arm,out] [--ks 3,4] [--json OUT]

Runs are compared only if every planned seed (--seeds) is present in every arm and nothing but the
arguments in --vary differs (encoding, steps, eval schedule, data sizes, optimiser). Per seed: AULC = mean over the evaluation steps of the mean CE over --ks (lower is better), and the first
step at which every k in --ks reaches accuracy 0.9 (None = not reached; counted as slower than any run that
reached it). Every file must be accepted by m1_check.py. Tests: exact one-sided sign-flip permutation of the paired AULC differences (arm better = lower);
Holm over the arms. A pass needs: all arms' files accepted, same evaluation steps, median paired difference
below 0 and Holm-adjusted p <= 0.05, and the arm not slower on the k = max(ks) threshold step in more seeds
than it is faster. Sample size, steps and budget are reported, not judged: too few seeds cannot pass.
"""
import argparse, glob, itertools, json, math, sys
sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))
import m1_check


def load(paths):
    runs, bad = {}, 0
    for f in sorted(paths):
        p, _ = m1_check.problems(f)
        with open(f) as fh:
            d = json.load(fh)
        if p:
            print("REJECT", f, p); bad += 1; continue
        s = d["args"]["seed"]
        if s in runs:
            raise SystemExit("two files with seed %d in one arm" % s)
        runs[s] = d
    return runs, bad


def aulc(d, ks):
    e = d["evals"]
    return sum(sum(x["by_k"][str(k)]["ce"] for k in ks) / len(ks) for x in e) / len(e)


def reach(d, ks, thr=0.9):
    """First evaluation step at which every k is at the threshold; None if never."""
    for x in d["evals"]:
        if all(x["by_k"][str(k)]["acc"] >= thr for k in ks):
            return x["step"]
    return None


def signflip(diffs):
    """Exact one-sided p that the mean paired difference is this low under random signs (arm better = lower)."""
    n = len(diffs)
    if n == 0 or n > 20:
        return None
    obs = sum(diffs) / n
    cnt = sum(1 for signs in itertools.product((1, -1), repeat=n) if sum(s * x for s, x in zip(signs, diffs)) / n <= obs + 1e-12)
    return cnt / 2 ** n


def holm(ps):
    order = sorted(range(len(ps)), key=lambda i: ps[i])
    out, worst = [0.0] * len(ps), 0.0
    for r, i in enumerate(order):
        worst = max(worst, min(1.0, (len(ps) - r) * ps[i]))
        out[i] = worst
    return out


def parse_seeds(text):
    """"10-17,20" -> [10, ..., 17, 20]."""
    out = []
    for part in text.split(","):
        a, _, b = part.partition("-")
        out += range(int(a), int(b or a) + 1)
    if not out or len(set(out)) != len(out):
        raise SystemExit("empty or duplicate seed list: %s" % text)
    return out


def check_args(base, arm, seeds, vary):
    """Baseline and arm may differ only in the arguments named in --vary; every other argument must match."""
    ref = base[seeds[0]]["args"]
    for s in seeds:
        for d in (base[s], arm[s]):
            keys = (set(ref) | set(d["args"])) - vary - {"seed"}
            diff = sorted(k for k in keys if ref.get(k) != d["args"].get(k))
            if diff:
                raise SystemExit("seed %d: argument(s) differ from the baseline and are not in --vary: %s" % (s, ", ".join(diff)))


def compare(base, arm, ks, seeds, vary):
    for name, runs in (("baseline", base), ("arm", arm)):
        missing = [s for s in seeds if s not in runs]
        extra = sorted(set(runs) - set(seeds))
        if missing or extra:
            raise SystemExit("%s: planned seeds missing %s, unplanned seeds %s" % (name, missing, extra))
    check_args(base, arm, seeds, vary)
    steps0 = [x["step"] for x in base[seeds[0]]["evals"]]
    for s in seeds:
        for d in (base[s], arm[s]):
            if [x["step"] for x in d["evals"]] != steps0 or d["args"]["steps"] != base[seeds[0]]["args"]["steps"]:
                raise SystemExit("seed %d: different evaluation steps or budget" % s)
    diffs = [aulc(arm[s], ks) - aulc(base[s], ks) for s in seeds]
    reach_b, reach_a = [reach(base[s], ks) for s in seeds], [reach(arm[s], ks) for s in seeds]
    faster = sum((a or math.inf) < (b or math.inf) for a, b in zip(reach_a, reach_b))
    slower = sum((a or math.inf) > (b or math.inf) for a, b in zip(reach_a, reach_b))
    diffs_sorted = sorted(diffs)
    med = diffs_sorted[len(diffs) // 2] if len(diffs) % 2 else sum(diffs_sorted[len(diffs) // 2 - 1:len(diffs) // 2 + 1]) / 2
    return {"n": len(seeds), "seeds": seeds, "aulc_diffs": diffs, "median_diff": med, "p_signflip": signflip(diffs),
            "faster": faster, "slower": slower, "reach_base": reach_b, "reach_arm": reach_a}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True); ap.add_argument("--arm", action="append", required=True, help="name=glob")
    ap.add_argument("--seeds", required=True, help="pre-registered seeds, e.g. 10-17; exactly these must exist in every arm")
    ap.add_argument("--vary", default="arm,out", help="arguments allowed to differ from the baseline")
    ap.add_argument("--ks", default="3,4"); ap.add_argument("--json"); ap.add_argument("--seeds-min", type=int, default=8)
    a = ap.parse_args(argv)
    ks = [int(x) for x in a.ks.split(",")]
    seeds, vary = parse_seeds(a.seeds), set(a.vary.split(","))
    base, b0 = load(glob.glob(a.base))
    if b0:
        raise SystemExit("baseline has %d rejected file(s)" % b0)
    names, res = [], {}
    bad = b0
    for spec in a.arm:
        name, g = spec.split("=", 1)
        runs, b = load(glob.glob(g))
        bad += b
        names.append(name)
        if b:   # an arm with a rejected file is not compared; it still counts in the Holm family, with p = 1
            res[name] = {"rejected": b, "n": len(runs), "p_signflip": 1.0, "median_diff": None, "faster": 0, "slower": 0}
            continue
        res[name] = compare(base, runs, ks, seeds, vary)
    adj = holm([res[n]["p_signflip"] for n in names])
    for n, p in zip(names, adj):
        res[n]["p_holm"] = p
        r = res[n]
        if r.get("rejected"):
            r["pass"] = False
            print("%-12s REJECTED: %d file(s) not accepted" % (n, r["rejected"]))
            continue
        r["pass"] = (bad == 0 and r["n"] >= a.seeds_min and r["median_diff"] < 0 and p <= 0.05 and r["slower"] <= r["faster"])
        print("%-12s n %d median AULC diff %+.4f p %.4f holm %.4f threshold-step faster %d slower %d  %s"
              % (n, r["n"], r["median_diff"], r["p_signflip"], p, r["faster"], r["slower"], "PASS" if r["pass"] else "no pass"))
    if bad:
        print("%d file(s) rejected: no comparison counts as a pass" % (bad))
    if a.json:
        with open(a.json, "w") as f:
            json.dump({"ks": ks, "arms": res}, f, indent=1, default=lambda o: None)
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

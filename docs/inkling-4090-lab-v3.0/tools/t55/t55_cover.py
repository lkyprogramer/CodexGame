#!/usr/bin/env python3
"""T55 coverage and an upper bound for per-round k from archived ASTRAL_SPEC_LOG rounds (CPU only).

usage: t55_cover.py <run dir> [...]   (T21-protocol dirs: ids.json, identity.txt, <config>.rounds.jsonl)

For each run and config: rounds per workload set, the k values used, mean accepted drafts, the share of
rounds that accepted every verified draft (censored: what a larger k would have accepted is unknown) and
the median round ms by k.

Upper bound over a burst policy, only where the run has a fixed-kmax config: an oracle that knows each
round's accepted count a (taken from the kmax run) verifies exactly a drafts, or takes a plain step when
a = 0. Round cost c(k): the median ms of the fixed-k config when the run has one ("fixed"), else the
median ms of the burst rounds that used k ("burst", assumption: the cost does not depend on the policy),
else, with --extrapolate-k1 and only for k = 1, 2 c(2) - c(3) ("x", assumption: linear in k), else the k is
missing and the bound is not computed. Plain step: the plain config's ms per round when
present, else c(1) (assumption). Burst and oracle are both sums of tokens over sums of round ms, so HTTP
and client overhead are excluded on both sides. The oracle is a bound, not a policy: it assumes the kmax
run's acceptance at a position also holds when fewer drafts are verified (T21's greedy-draft argument;
for drafts that read the verified rows' hidden states this is an assumption).
"""
import json
import statistics as st
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "t21"))
from t21_rounds import split_archived_requests  # noqa: E402

SETS = ("sn", "sc", "ln", "lc")
MIN_N = 20


def load(p):
    return [json.loads(x) for x in open(p) if x.strip()]


def by_set(run, cfg):
    ids = json.load(open(run / "ids.json"))
    reps = int((run / "identity.txt").read_text().split("reps ")[-1].split()[0])
    order = [ids[0]] + ids * reps
    rounds = load(run / (cfg + ".rounds.jsonl"))
    reqs, startup = split_archived_requests(rounds, order)
    out = defaultdict(list)
    for case, rq in list(zip(order, reqs))[1:]:
        out[case["set"]].extend(rq)
    return out, startup


def med_ms_by_k(rows):
    d = defaultdict(list)
    for r in rows:
        d[r["k"]].append(r["ms"])
    return {k: st.median(v) for k, v in d.items() if len(v) >= MIN_N}


def tps(rows):
    return 1e3 * sum(r["acc"] + 1 for r in rows) / sum(r["ms"] for r in rows)


def run_report(run):
    cfgs = sorted(p.name[:-len(".rounds.jsonl")] for p in run.glob("*.rounds.jsonl"))
    data = {}
    print("## %s" % run)
    for c in cfgs:
        try:
            data[c], startup = by_set(run, c)
        except (ValueError, KeyError, OSError) as e:
            print("  %s: attribution failed (%s), skipped" % (c, e))
            continue
        for s in SETS:
            rows = data[c].get(s, [])
            if not rows:
                continue
            ks = Counter(r["k"] for r in rows)
            cens = sum(r["acc"] == r["k"] for r in rows) / len(rows)
            msk = med_ms_by_k(rows)
            print("  %-8s %s rounds %5d  k used %s  mean acc %.2f  censored %.2f  ms by k %s" % (
                c, s, len(rows), dict(sorted(ks.items())), st.mean(r["acc"] for r in rows), cens,
                {k: round(v, 2) for k, v in sorted(msk.items())}))
    fixed = sorted((int(c[1:]), c) for c in data if c[0] == "k" and c[1:].isdigit())
    if not fixed:
        print("  no fixed-k config: coverage only, no bound")
        return
    kmax, kc = fixed[-1]
    bursts = [c for c in data if c.startswith(("burst", "model"))]
    for s in SETS:
        acc = [min(r["acc"], kmax) for r in data[kc].get(s, [])]
        if not acc:
            continue
        cost, src = {}, {}
        for k in range(1, kmax + 1):
            fk = "k%d" % k
            m = med_ms_by_k(data[fk].get(s, [])) if fk in data else {}
            if k in m:
                cost[k], src[k] = m[k], "fixed"
                continue
            pooled = [r for b in bursts for r in data[b].get(s, []) if r["k"] == k]
            if len(pooled) >= MIN_N:
                cost[k], src[k] = st.median(r["ms"] for r in pooled), "burst"
        if 1 not in cost and EXTRAPOLATE and 2 in cost and 3 in cost:
            cost[1], src[1] = 2 * cost[2] - cost[3], "x"
        if "plain" in data and data["plain"].get(s):
            plain_ms, psrc = st.median(r["ms"] for r in data["plain"][s]), "plain"
        elif 1 in cost:
            plain_ms, psrc = cost[1], "c(1)"
        else:
            plain_ms, psrc = None, None
        need = sorted({a for a in acc if a > 0} - set(cost))
        if need or (0 in acc and plain_ms is None):
            print("  BOUND %s: missing round cost for k %s%s -> not computed" % (s, need, " and plain" if plain_ms is None else ""))
            continue
        toks = sum(a + 1 for a in acc)
        ms = sum(cost[a] if a > 0 else plain_ms for a in acc)
        oracle = 1e3 * toks / ms
        fixed_best = max((1e3 * st.mean(min(a, k) + 1 for a in acc) / cost[k], k) for k in cost)
        srcs = "".join(src[k][0] for k in sorted(src))
        for b in bursts:
            rows = data[b].get(s, [])
            if rows:
                bt = tps(rows)
                print("  BOUND %s vs %-7s burst %.1f tok/s (rounds), oracle %.1f -> upper bound %+.1f%%  (best offline fixed k%d %.1f, %+.1f%%; costs %s, plain step %s, censored at k%d %.2f)" % (
                    s, b, bt, oracle, 100 * (oracle / bt - 1), fixed_best[1], fixed_best[0], 100 * (fixed_best[0] / bt - 1), srcs, psrc, kmax,
                    sum(a == kmax for a in acc) / len(acc)))


EXTRAPOLATE = "--extrapolate-k1" in sys.argv
for d in [a for a in sys.argv[1:] if not a.startswith("--")]:
    run_report(Path(d))

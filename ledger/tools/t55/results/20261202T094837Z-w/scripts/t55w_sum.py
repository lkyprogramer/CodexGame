"""T55 W summary: cost table, oracle bound over burst, offline policy estimates and the frozen decisions.

usage: t55w_sum.py RUN_DIR CONTRACT
Exit 0 when every validity check passes (whatever the decisions), 1 otherwise.
"""
import json
import re
import statistics as st
import sys
from pathlib import Path

PROBE_AFTER = 8


def rounds_of(path):
    return [json.loads(x) for x in path.read_text().splitlines() if x.strip()]


def tps(tok, ms):
    return 1e3 * tok / ms if ms > 0 else float("nan")


def sim_fixed(rs, cost, k):
    return sum(min(r["acc"], k) + 1 for r in rs), sum(cost[k] for _ in rs)


def sim_oracle(rs, cost, plain):
    return sum(r["acc"] + 1 for r in rs), sum(cost[r["acc"]] if r["acc"] else plain for r in rs)


def sim_depth(rs, cost, plain, lam):
    r = [0.5] * 7
    tok = ms = 0.0
    idle = 0
    for x in rs:
        if idle >= PROBE_AFTER:
            L = 1
        else:
            L, best, e, prod = 0, 1.0 / plain, 1.0, 1.0
            for j in range(1, 8):
                prod *= r[j - 1]
                e += prod
                if e / cost[j] > best:
                    L, best = j, e / cost[j]
        acc = min(x["acc"], L)
        tok += acc + 1
        ms += cost[L] if L else plain
        if L == 0:
            idle += 1
            continue
        idle = 0
        for j in range(acc):
            r[j] = lam * r[j] + (1 - lam)
        if acc < L:
            r[acc] = lam * r[acc]
    return tok, ms


def sim_chance(rs, cost, plain, tau):
    tok = ms = 0.0
    for x in rs:
        L, prod = 0, 1.0
        for j, c in enumerate(x["chance"][:7], 1):
            prod *= c
            if prod < tau:
                break
            L = j
        tok += min(x["acc"], L) + 1
        ms += cost[L] if L else plain
    return tok, ms


def crossfit(per_prompt, params, sim):
    """per_prompt: list of round lists; folds by index parity; returns (tps, chosen per fold)."""
    folds = {0: [i for i in range(len(per_prompt)) if i % 2 == 0], 1: [i for i in range(len(per_prompt)) if i % 2 == 1]}
    tok = ms = 0.0
    chosen = {}
    for f in (0, 1):
        if not folds[f]:
            continue
        other = folds[1 - f] or folds[f]

        def score(q):
            t = m = 0.0
            for i in other:
                a, b = sim(per_prompt[i], q)
                t, m = t + a, m + b
            return tps(t, m)
        best = max(params, key=lambda q: (score(q), -params.index(q)))
        chosen[f] = best
        for i in folds[f]:
            a, b = sim(per_prompt[i], best)
            tok, ms = tok + a, ms + b
    return tps(tok, ms), chosen


def main():
    run, contract = Path(sys.argv[1]), json.loads(Path(sys.argv[2]).read_text())
    plan = [line.split("\t") for line in (run / "plan.tsv").read_text().splitlines() if line]
    bad, out = [], []
    logs, plain = {}, {}
    for name, phase, b, i, d, k, pol, n, chk, ch in plan:
        rc = (run / "out" / f"{name}.rc")
        log = run / "log" / f"{name}.jsonl"
        if not rc.exists() or rc.read_text().strip() != "0" or not log.exists():
            bad.append(f"{name}: rc {rc.read_text().strip() if rc.exists() else 'missing'} or no log")
            continue
        rs = rounds_of(log)
        if len(rs) < contract["validity"]["min_rounds"]:
            bad.append(f"{name}: {len(rs)} rounds")
        if pol == "fixed" and any(r["k"] != int(k) for r in rs):
            bad.append(f"{name}: a fixed-k log has other k")
        if ch == "1" and any(len(r.get("chance", [])) != 7 or not all(0 < c <= 1 for c in r["chance"]) for r in rs):
            bad.append(f"{name}: chances missing or out of range")
        logs[name] = rs
        if chk == "1":
            text = (run / "out" / f"{name}.txt").read_text()
            m = re.search(r"plain decode (\d+) tok at ([0-9.]+) tok/s; spec output equals plain greedy for the first (\d+) / (\d+)", text)
            if not m or m.group(3) != m.group(4) or int(m.group(4)) != int(n):
                bad.append(f"{name}: spec == plain check missing or failed")
            else:
                plain[b] = 1e3 / float(m.group(2))
    cells, decisions = [], []
    lam, tau = contract["estimates"]["grids"]["lambda"], contract["estimates"]["grids"]["tau"]
    for bk in contract["buckets"]:
        b = bk["id"]
        count = len(bk.get("prompts") or bk["offsets"])
        for d in bk["drafts"]:
            cost = {}
            for k in range(1, 8):
                rs = logs.get(f"cost_{b}_0_{d}_k{k}")
                if rs:
                    cost[k] = st.median(r["ms"] for r in rs)
            kb = contract["drafts"][d]["burst_k"]
            k7 = [logs.get(f"acc_{b}_{i}_{d}_k7") for i in range(count)]
            bu = [logs.get(f"burst_{b}_{i}_{d}_k{kb}") for i in range(count)]
            if len(cost) < 7 or b not in plain or any(x is None for x in k7 + bu):
                bad.append(f"{b} {d}: incomplete cell")
                continue
            p = plain[b]
            burst = tps(sum(r["acc"] + 1 for x in bu for r in x), sum(r["ms"] for x in bu for r in x))
            allk7 = [r for x in k7 for r in x]
            orc = tps(*sim_oracle(allk7, cost, p))
            fixed = {k: tps(*sim_fixed(allk7, cost, k)) for k in range(1, 8)}
            kbest = max(fixed, key=lambda k: fixed[k])
            dep, dch = crossfit(k7, lam, lambda rs, q: sim_depth(rs, cost, p, q))
            line = (f"{b:5s} {d}: plain {p:.2f} ms/tok; c(k) " + " ".join(f"{cost[k]:.2f}" for k in range(1, 8))
                    + f"; burst {burst:.1f} tok/s; oracle {orc:.1f} ({orc / burst - 1:+.1%}); best fixed k{kbest} {fixed[kbest]:.1f} ({fixed[kbest] / burst - 1:+.1%})"
                    + f"; depth policy {dep:.1f} ({dep / burst - 1:+.1%}, lambda {dch})")
            cell = {"b": b, "d": d, "bound": orc / burst - 1, "depth": dep / burst - 1}
            if d == "df2":
                chn, cch = crossfit(k7, tau, lambda rs, q: sim_chance(rs, cost, p, q))
                line += f"; chance policy {chn:.1f} ({chn / burst - 1:+.1%}, tau {cch})"
                cell["chance"] = chn / burst - 1
            acc = [r["acc"] for r in allk7]
            line += f"; k7 mean acc {st.mean(acc):.2f}, all 7 accepted {sum(a == 7 for a in acc) / len(acc):.2f}"
            out.append(line)
            cells.append(cell)
    for c in cells:
        decisions.append(f"prune dynamic k in {c['b']} {c['d']}: {'yes' if c['bound'] < 0.015 else 'no'} (oracle bound {c['bound']:+.1%})")
    for pol in ("depth", "chance"):
        vals = [c[pol] for c in cells if pol in c]
        if not vals:
            continue
        ok = sum(v >= 0.03 for v in vals) >= 2 and min(vals) >= -0.01
        decisions.append(f"policy {pol}: {'IMPLEMENT' if ok else 'NO_BENEFIT'} (cells >= +3%: {sum(v >= 0.03 for v in vals)}, worst {min(vals):+.1%})")
    print("\n".join(out + decisions))
    if bad:
        for x in bad[:30]:
            print("INVALID:", x)
        print(f"T55 W: INVALID ({len(bad)} problems)")
        return 1
    print("T55 W: VALID")
    return 0


if __name__ == "__main__":
    sys.exit(main())

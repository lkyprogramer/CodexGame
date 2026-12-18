"""T55 step 2 input: the chance-window policy on the W data with one tau for every bucket.

usage: t55c_tau.py W_RUN_DIR W_CONTRACT
For the DFlash2 buckets, against measured burst: the W rule (a window of 0 drafts is a plain step)
and the implementable variants with at least 1 or 2 drafts per round (the engine's round graphs
need k >= 1; kmin defaults to 2). Prints the gain per bucket for each tau, and the tau with the
best worst-bucket gain for each variant (in-sample on W; the A/B validates it on new prompts).
"""
import json
import statistics as st
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import t55w_sum as W  # noqa: E402


def sim(rs, cost, plain, tau, lmin):
    tok = ms = 0.0
    for x in rs:
        L, prod = 0, 1.0
        for j, c in enumerate(x["chance"][:7], 1):
            prod *= c
            if prod < tau:
                break
            L = j
        L = max(L, lmin)
        tok += min(x["acc"], L) + 1
        ms += cost[L] if L else plain
    return tok, ms


def main():
    run, contract = Path(sys.argv[1]), json.loads(Path(sys.argv[2]).read_text())
    plan = [line.split("\t") for line in (run / "plan.tsv").read_text().splitlines() if line]
    logs, plain = {}, {}
    for name, phase, b, i, d, k, pol, n, chk, ch in plan:
        logs[name] = W.rounds_of(run / "log" / f"{name}.jsonl")
        if chk == "1":
            import re
            m = re.search(r"plain decode (\d+) tok at ([0-9.]+) tok/s", (run / "out" / f"{name}.txt").read_text())
            plain[b] = 1e3 / float(m.group(2))
    taus = [round(0.05 * i, 2) for i in range(1, 20)]
    cells = []
    for bk in contract["buckets"]:
        b, count = bk["id"], len(bk.get("prompts") or bk["offsets"])
        if "df2" not in bk["drafts"]:
            continue
        cost = {k: st.median(r["ms"] for r in logs[f"cost_{b}_0_df2_k{k}"]) for k in range(1, 8)}
        k7 = [r for i in range(count) for r in logs[f"acc_{b}_{i}_df2_k7"]]
        bu = [r for i in range(count) for r in logs[f"burst_{b}_{i}_df2_k7"]]
        burst = W.tps(sum(r["acc"] + 1 for r in bu), sum(r["ms"] for r in bu))
        cells.append((b, cost, k7, burst, plain[b]))
    for lmin, label in ((0, "W rule (0 drafts = plain step)"), (1, "at least 1 draft"), (2, "at least 2 drafts")):
        print(f"== {label}")
        print("tau   " + "  ".join(f"{c[0]:>6s}" for c in cells) + "   worst   mean")
        best = None
        for tau in taus:
            g = [W.tps(*sim(k7, cost, p, tau, lmin)) / burst - 1 for b, cost, k7, burst, p in cells]
            worst, mean = min(g), sum(g) / len(g)
            print(f"{tau:4.2f}  " + "  ".join(f"{x:+6.1%}" for x in g) + f"   {worst:+6.1%} {mean:+6.1%}")
            if best is None or worst > best[1]:
                best = (tau, worst, mean)
        print(f"best worst-bucket tau {best[0]}: worst {best[1]:+.1%}, mean {best[2]:+.1%}")


if __name__ == "__main__":
    main()

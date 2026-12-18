"""T55 W: prompt ids and the run plan from the frozen contract.

usage: t55w_plan.py CONTRACT RUN_DIR W2_T13_DIR T17_IDS_JSON
Writes RUN_DIR/inputs/<bucket>_<i>.ids and RUN_DIR/plan.tsv
(name, phase, bucket, prompt, draft, k, policy, n, check, chance).
"""
import json
import sys
from pathlib import Path


def plan(contract):
    rows = []
    n = contract["n"]
    for b in contract["buckets"]:
        count = len(b.get("prompts") or b["offsets"])
        for d in b["drafts"]:
            for k in range(1, 8):
                rows.append((f"cost_{b['id']}_0_{d}_k{k}", "cost", b["id"], 0, d, k, "fixed", n["cost"], 0, 0))
            for i in range(count):
                rows.append((f"acc_{b['id']}_{i}_{d}_k7", "acc", b["id"], i, d, 7, "fixed", n["acc"], int(i == 0 and d == "df2"), int(d == "df2")))
                kb = contract["drafts"][d]["burst_k"]
                rows.append((f"burst_{b['id']}_{i}_{d}_k{kb}", "burst", b["id"], i, d, kb, "burst", n["burst"], 0, 0))
    return rows


def main():
    contract = json.loads(Path(sys.argv[1]).read_text())
    run, w2, corpus = Path(sys.argv[2]), Path(sys.argv[3]), Path(sys.argv[4])
    out = run / "inputs"
    out.mkdir(parents=True, exist_ok=False)
    ids = json.loads(corpus.read_text())
    for b in contract["buckets"]:
        if "prompts" in b:
            for i, p in enumerate(b["prompts"]):
                (out / f"{b['id']}_{i}.ids").write_text((w2 / f"{p}.ids").read_text())
        else:
            for i, off in enumerate(b["offsets"]):
                s = ids[off:off + b["len"]]
                if len(s) != b["len"]:
                    sys.exit(f"{b['id']} offset {off}: corpus too short")
                (out / f"{b['id']}_{i}.ids").write_text(" ".join(map(str, s)))
    rows = plan(contract)
    (run / "plan.tsv").write_text("".join("\t".join(map(str, r)) + "\n" for r in rows))
    print(f"{len(rows)} runs")


if __name__ == "__main__":
    main()

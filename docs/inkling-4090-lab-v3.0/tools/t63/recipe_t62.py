"""T62 read-window oracle, as frozen cases. Inputs are the oracle's own parameters, so a missed
input cannot be hidden by a repeated one (the historical script ran 269 loops over 237 inputs)."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "t62"))
import oracle

FILES = ("t63/recipe_t62.py", "t63/lab.py", "t62/oracle.py", "../tests/test_t62.py")
REAL_CAP = 204800 + 2048


def cases():
    out = []

    def add(kind, inp, control=False):
        out.append({"id": kind + "/" + "_".join(map(str, inp.values())), "input": dict(inp, kind=kind),
                    "expect": "must_fail" if control else "pass", "control": control})

    seen = set()
    for W in (4, 16, 128, 2048):
        for B in (1, 4, 8):
            for P0 in (0, 1, W - 1, W, W + 1, 2 * W, 2 * W + 1, 204800):
                for d in (1, B, B + 8):
                    P = P0
                    cap = P + d
                    key = (W, B, P, cap)
                    if cap < B or P < 0 or key in seen:
                        continue
                    seen.add(key)
                    add("base", {"W": W, "B": B, "P": P, "cap": cap})
    for W in (128, 2048):
        for B in (1, 8):
            for P in (2 * W + 1, 204800):
                cap = P + B
                s = oracle.skipped_chunks(P, W, B, 2048, cap)
                if s * 2048 + 2048 <= P:
                    add("extra_chunk", {"W": W, "B": B, "P": P, "cap": cap}, control=True)
    plans = [[[2048] * 6], [[2047, 1] * 4], [[1] * 40 + [2048] * 5], [[1024] * 9 + [512, 256, 1]],
             [[2048] * 3, [300], [2048, 2048, 7], [1]], [[4096 // 2] * 2, [1] * 5, [2048] * 4],
             [[5], [2048] * 5, [2, 1, 1]], [[1024] * 7, [1024, 512]]]
    for W in (16, 128, 2048):
        for B in (1, 4, 8):
            for k, segs in enumerate(plans):
                cap = sum(map(sum, segs)) + 64
                add("stress", {"W": W, "B": B, "plan": k, "cap": cap})
                total = cap - 64
                if total > W + 2048 + 1:
                    add("over_skip", {"W": W, "B": B, "plan": k, "cap": cap}, control=True)
    for W in (16, 128, 2048):
        for B in (1, 4, 8):
            add("tight_rule", {"W": W, "B": B, "extra": 1})
            add("tight_extra", {"W": W, "B": B, "extra": 2}, control=True)
    for extra in (0, 1):  # the 200K configuration of the engine: 99 of 100 chunks are skipped
        add("real", {"P": 204800, "W": 2048, "B": 8, "chunk": 2048, "cap": REAL_CAP, "skip_extra": extra},
            control=extra == 1)
    return out


def execute(i):
    k = i["kind"]
    if k == "base":
        s = oracle.skipped_chunks(i["P"], i["W"], i["B"], 2048, i["cap"])
        ok = oracle.check(i["P"], i["W"], i["B"], 2048, i["cap"], 2048, s)
    elif k == "extra_chunk":
        s = oracle.skipped_chunks(i["P"], i["W"], i["B"], 2048, i["cap"])
        ok = oracle.check(i["P"], i["W"], i["B"], 2048, i["cap"], 2048, s + 1)
    elif k in ("stress", "over_skip"):
        segs = PLANS[i["plan"]]
        ok = oracle.simulate(segs, i["W"], i["B"], i["cap"], 2048, extra=0 if k == "stress" else i["W"] + 2048)
    elif k in ("tight_rule", "tight_extra"):
        segs = [[1] * (i["W"] + i["B"] + 200)]
        ok = oracle.simulate(segs, i["W"], i["B"], len(segs[0]) + 64, 2048, extra=i["extra"])
    elif k == "real":
        s = oracle.skipped_chunks(i["P"], i["W"], i["B"], i["chunk"], i["cap"])
        ok = oracle.check(i["P"], i["W"], i["B"], i["chunk"], i["cap"], i["chunk"], s + i["skip_extra"])
        return ("pass" if ok else "fail"), {"skip": s, "of": i["P"] // i["chunk"]}
    else:
        raise ValueError(k)
    return ("pass" if ok else "fail"), None


PLANS = [[[2048] * 6], [[2047, 1] * 4], [[1] * 40 + [2048] * 5], [[1024] * 9 + [512, 256, 1]],
         [[2048] * 3, [300], [2048, 2048, 7], [1]], [[4096 // 2] * 2, [1] * 5, [2048] * 4],
         [[5], [2048] * 5, [2, 1, 1]], [[1024] * 7, [1024, 512]]]


def summary(rows):
    return {"base": sum(r["id"].startswith("base/") for r in rows),
            "skip_real": [r["detail"] for r in rows if r["id"].startswith("real/") and r["outcome"] == "pass"]}

#!/usr/bin/env python3
"""Generate frozen 4-family formal evaluation/train/confirm JSONL datasets for Inkling G1/G2/G3.

Splits (strictly disjoint variable/key/tag pools and zero prefix overlap):
  - formal_dev.jsonl:     32 groups * 2 (orig + cf) = 64 items (seed 1001)
  - formal_train.jsonl:   128 independent items                (seed 2002)
  - formal_confirm.jsonl: 32 groups * 2 (orig + cf) = 64 items (seed 3003)

Every prompt ends with '== ' and target is an exact non-negative integer string
(or signed integer string — let's keep all targets non-negative integers so token
boundaries are super clean and check with tokenizer.json!).
"""
import hashlib
import json
import pathlib
import random
import sys

RUN = pathlib.Path(__file__).resolve().parent

POOLS = {
    "dev": {
        "vars": ("alpha", "beta", "gamma"),
        "keys": [f"K{i:02d}" for i in range(10, 30)],
        "tags": ("red", "blue", "mint", "gold"),
        "ids": [f"d{i:02d}" for i in range(1, 20)],
    },
    "train": {
        "vars": ("px", "py", "pz"),
        "keys": [f"N{i:02d}" for i in range(30, 50)],
        "tags": ("oak", "elm", "ash", "fir"),
        "ids": [f"t{i:02d}" for i in range(1, 20)],
    },
    "confirm": {
        "vars": ("u1", "u2", "u3"),
        "keys": [f"Q{i:02d}" for i in range(50, 70)],
        "tags": ("north", "south", "east", "west"),
        "ids": [f"c{i:02d}" for i in range(1, 20)],
    },
}


def eval_python_expr(code: str, varname: str) -> int:
    ns = {}
    exec(compile(code, "<gen>", "exec"), {"__builtins__": {"sum": sum, "len": len, "max": max, "min": min, "abs": abs}}, ns)
    val = ns[varname]
    assert isinstance(val, int) and not isinstance(val, bool)
    return val


def gen_arith_code(rng: random.Random, pool: dict):
    a, b, c = pool["vars"]
    nums = [rng.randint(3, 19) for _ in range(5)]
    mod_v = rng.choice([7, 9, 11, 13])
    thresh = rng.randint(10, 25)
    k_pick = rng.randint(2, 4)

    def build(n):
        code = (
            f"{a} = [{n[0]}, {n[1]}, {n[2]}, {n[3]}, {n[4]}]\n"
            f"{b} = sum({a}[:{k_pick}]) % {mod_v}\n"
            f"{c} = ({a}[3] + {a}[4]) * ({b} + 1)\n"
            f"if {c} > {thresh}:\n"
            f"    result = ({c} - {b} * 2) % 97\n"
            f"else:\n"
            f"    result = ({c} + {a}[0]) % 97"
        )
        ans = eval_python_expr(code, "result")
        prefix = code + "\nassert result == "
        return prefix, str(ans)

    orig_p, orig_t = build(nums)
    for delta in (1, 2, -1, 3, -2, 4):
        cf_nums = list(nums)
        cf_nums[1] = max(1, nums[1] + delta)
        cf_p, cf_t = build(cf_nums)
        if cf_t != orig_t:
            return (orig_p, orig_t), (cf_p, cf_t)
    raise RuntimeError("failed to find distinct cf for arith_code")


def gen_state_track(rng: random.Random, pool: dict):
    x, y, z = pool["vars"]
    init = [rng.randint(2, 15), rng.randint(2, 15), rng.randint(2, 15)]
    steps = rng.randint(4, 6)
    ops = []
    for _ in range(steps):
        kind = rng.choice(["add_xy", "swap_yz", "cond_xz", "mul_mod", "sub_abs"])
        ops.append((kind, rng.randint(1, 7), rng.choice([11, 13, 17, 19])))
    target_var = rng.choice([x, y, z])

    def build(op_list, iv):
        lines = [f"{x}, {y}, {z} = {iv[0]}, {iv[1]}, {iv[2]}"]
        for kind, k, m in op_list:
            if kind == "add_xy":
                lines.append(f"{x} = ({x} + {y} + {k}) % {m}")
            elif kind == "swap_yz":
                lines.append(f"{y}, {z} = {z}, ({y} + {k}) % {m}")
            elif kind == "cond_xz":
                lines.append(f"if {x} >= {z}: {z} = ({z} + {k}) % {m}")
                lines.append(f"else: {x} = ({x} + {k}) % {m}")
            elif kind == "mul_mod":
                lines.append(f"{y} = ({y} * 2 + {z} + {k}) % {m}")
            elif kind == "sub_abs":
                lines.append(f"{z} = abs({x} - {y}) + {k}")
        code = "\n".join(lines)
        ans = eval_python_expr(code, target_var)
        prefix = code + f"\nassert {target_var} == "
        return prefix, str(ans)

    orig_p, orig_t = build(ops, init)
    for idx in range(len(ops) - 1, -1, -1):
        for delta in (2, 3, 1, 4, -1, 5):
            cf_ops = list(ops)
            kind, k, m = cf_ops[idx]
            cf_ops[idx] = (kind, max(1, k + delta), m)
            cf_p, cf_t = build(cf_ops, init)
            if cf_t != orig_t:
                return (orig_p, orig_t), (cf_p, cf_t)
    for pos in range(3):
        for delta in (1, 2, 3, -1):
            cf_iv = list(init)
            cf_iv[pos] = max(1, cf_iv[pos] + delta)
            cf_p, cf_t = build(ops, cf_iv)
            if cf_t != orig_t:
                return (orig_p, orig_t), (cf_p, cf_t)
    raise RuntimeError("failed to find distinct cf for state_track")


def gen_multihop(rng: random.Random, pool: dict):
    keys = rng.sample(pool["keys"], 12)
    hops = rng.randint(3, 5)
    path = keys[: hops + 1]
    distractors = keys[hops + 1 :]
    alt_term = distractors[0]
    edges = {path[i]: path[i + 1] for i in range(hops)}
    for i in range(1, len(distractors) - 1):
        edges[distractors[i]] = distractors[i + 1]
    # Add a couple of extra dead-end pointer edges
    term_candidates = [path[-1], alt_term, distractors[-1]]
    codes = {}
    used_vals = set()
    for tk in term_candidates:
        v = rng.randint(100, 999)
        while v in used_vals:
            v = rng.randint(100, 999)
        used_vals.add(v)
        codes[tk] = v
    # Also assign a few unused distractor keys to other nodes so table is ~10-12 entries
    table_order = list(edges.items())
    rng.shuffle(table_order)
    code_order = list(codes.items())
    rng.shuffle(code_order)

    def solve(ed, cd, start):
        cur = start
        for _ in range(20):
            if cur in cd:
                return cd[cur]
            cur = ed[cur]
        raise RuntimeError("cycle")

    def build(ed, cd):
        lines = ["table = {"]
        for k, v in table_order:
            vv = ed[k]
            lines.append(f'    "{k}": "{vv}",')
        lines.append("}")
        code_str = ", ".join(f'"{k}": {v}' for k, v in code_order)
        lines.append(f"codes = {{{code_str}}}")
        lines.append(f'cur = "{path[0]}"')
        lines.append("while cur in table:")
        lines.append("    cur = table[cur]")
        lines.append("final_code = codes[cur]")
        ans = solve(ed, cd, path[0])
        assert ans == eval_python_expr("\n".join(lines), "final_code")
        return "\n".join(lines) + "\nassert final_code == ", str(ans)

    orig_p, orig_t = build(edges, codes)
    # Counterfactual: redirect one active hop edge to alt_term (or distractors[0])
    flip_idx = rng.randint(0, hops - 1)
    cf_edges = dict(edges)
    cf_edges[path[flip_idx]] = alt_term
    cf_p, cf_t = build(cf_edges, codes)
    assert cf_t != orig_t
    return (orig_p, orig_t), (cf_p, cf_t)


def gen_struct_json(rng: random.Random, pool: dict):
    n_rec = rng.randint(5, 7)
    tags = pool["tags"]
    ids = rng.sample(pool["ids"], n_rec)
    target_tag = rng.choice(tags[:2])
    want_active = rng.choice([True, False])
    agg = rng.choice(["sum", "max"])
    records = []
    for i in range(n_rec):
        records.append({
            "id": ids[i],
            "tag": target_tag if i < 2 else rng.choice(tags),
            "active": want_active if i == 0 else rng.choice([True, False]),
            "v": rng.randint(5, 45),
        })
    rng.shuffle(records)

    def build(recs):
        j = json.dumps(recs, separators=(",", ":"))
        act_py = "True" if want_active else "False"
        fn = "sum" if agg == "sum" else "max"
        code = (
            f"true, false = True, False\n"
            f"rows = {j}\n"
            f'vals = [r["v"] for r in rows if r["tag"] == "{target_tag}" and r["active"] is {act_py}]\n'
            f"ans = {fn}(vals) if vals else 0"
        )
        # Independent calculation
        ind = [r["v"] for r in recs if r["tag"] == target_tag and r["active"] is want_active]
        expected = (sum(ind) if agg == "sum" else max(ind)) if ind else 0
        ans = eval_python_expr(code, "ans")
        assert ans == expected
        return code + "\nassert ans == ", str(ans)

    orig_p, orig_t = build(records)
    for i, r in enumerate(records):
        if r["tag"] == target_tag:
            cf_recs = [dict(x) for x in records]
            cf_recs[i]["active"] = not cf_recs[i]["active"]
            cf_p, cf_t = build(cf_recs)
            if cf_t != orig_t:
                return (orig_p, orig_t), (cf_p, cf_t)
            cf_recs[i]["active"] = r["active"]
            cf_recs[i]["v"] = r["v"] + 11
            cf_p, cf_t = build(cf_recs)
            if cf_t != orig_t:
                return (orig_p, orig_t), (cf_p, cf_t)
    # Fix typo if reached — ensure return order is always (orig, cf)
    raise RuntimeError("failed to find distinct cf for struct_json")


GENS = {
    "arith_code": gen_arith_code,
    "state_track": gen_state_track,
    "multihop": gen_multihop,
    "struct_json": gen_struct_json,
}


def make_split(split: str, seed: int, n_groups_per_family: int, paired: bool):
    rng = random.Random(seed)
    pool = POOLS[split]
    rows = []
    for fam in ("arith_code", "state_track", "multihop", "struct_json"):
        for g in range(n_groups_per_family):
            gid = f"{split}-{fam}-{g:02d}"
            (op, ot), (cp, ct) = GENS[fam](rng, pool)
            assert ot != ct
            if paired:
                rows.append(dict(group_id=gid, case_id=gid + "-orig", variant="orig",
                                 split=split, family=fam, prefix=op, target=ot))
                rows.append(dict(group_id=gid, case_id=gid + "-cf", variant="cf",
                                 split=split, family=fam, prefix=cp, target=ct))
            else:
                rows.append(dict(group_id=gid, case_id=gid, variant="train",
                                 split=split, family=fam, prefix=op, target=ot))
    return rows


def main():
    dev = make_split("dev", 1001, 8, paired=True)
    train = make_split("train", 2002, 32, paired=False)
    confirm = make_split("confirm", 3003, 8, paired=True)

    # Zero prefix overlap across splits
    p_dev = {r["prefix"] for r in dev}
    p_train = {r["prefix"] for r in train}
    p_confirm = {r["prefix"] for r in confirm}
    assert len(p_dev) == len(dev) and len(p_train) == len(train) and len(p_confirm) == len(confirm)
    assert not (p_dev & p_train) and not (p_dev & p_confirm) and not (p_train & p_confirm)

    hashes = {}
    for name, rows in (("formal_dev.jsonl", dev), ("formal_train.jsonl", train), ("formal_confirm.jsonl", confirm)):
        path = RUN / name
        data = "".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n" for r in rows).encode()
        path.write_bytes(data)
        hashes[name] = hashlib.sha256(data).hexdigest()
        print(f"WROTE {name}: {len(rows)} items, sha256={hashes[name]}")

    hashes["make_formal_data.py"] = hashlib.sha256(pathlib.Path(__file__).read_bytes()).hexdigest()
    (RUN / "formal_data.sha256").write_text(
        "".join(f"{h}  {n}\n" for n, h in sorted(hashes.items()))
    )
    print("WROTE formal_data.sha256")


if __name__ == "__main__":
    main()

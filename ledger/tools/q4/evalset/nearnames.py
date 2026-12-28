#!/usr/bin/env python3
"""Near-name control set: 48 synthetic worlds, four related questions each, and a paired scorer (v3.0.525).

A world is one F2 table of evalset.py (its own names, facts and relation chain). Its questions:
  orig   the F2 question: follow the chain of relations
  swap   the last hop's row and its near-duplicate's row have exchanged their objects; nothing else changes, so the right answer is
         now the name that was the near-name trap, and the old answer is the trap
  noise  the chain's and the near-duplicates' rows keep their text; the other rows' objects are dealt out again within their relation
         and all rows are in another order; the answer stays
  split  the original table; every hop asked as a lookup of its own, all subjects given
What the pairs tell: orig wrong and split right: the chain, not the reading of a row. orig and swap both answered with the same name: the
binding of the name is lost and a prior decides. orig right and noise wrong: sensitivity to place. split wrong: a row is misread.

usage:
  nearnames.py build --out items.jsonl [--heldout]     48 worlds: 8 each of depth 2, 3, 4, 5, 6 and 8 (depth 8 reported apart)
  nearnames.py score items.jsonl runs.jsonl            runs.jsonl: evalset_run.py's output, one run of every item
  nearnames.py template items.jsonl                    an empty result table (NOT_RUN)
  nearnames.py selftest

Seeds: 2000.. (development, in evalset's reserved range); --heldout 102000.. (use once, for the confirming run). The worlds of the two sets
and of every earlier F2 set (seeds 0-999, 100000-100999) differ.
"""
import hashlib
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import evalset as E  # noqa: E402

VERSION = "n1.0"
DEPTHS = (2, 3, 4, 5, 6, 8)
PER_DEPTH = 8
VARIANTS = ("orig", "swap", "noise", "split")
SEED0 = {False: 2000, True: 102000}


def _parse(prompt):
    intro, table, _ = prompt.split("\n\n", 2)
    rows = [tuple(line.split(" | ")) for line in table.split("\n")]
    start = re.search(r"^Start from (.+) and follow these relations in order:$", prompt, re.M).group(1)
    return intro, rows, start, re.findall(r"^\d+\. (.+)$", prompt, re.M)


def _text(prompt, rows):
    intro, _, rest = prompt.split("\n\n", 2)
    return "%s\n\n%s\n\n%s" % (intro, "\n".join(" | ".join(r) for r in rows), rest)


def _near(a, b):
    """The same name but for one vowel."""
    d = [(x, y) for x, y in zip(a.lower(), b.lower()) if x != y]
    return len(a) == len(b) and len(d) == 1 and all(c in "aeiou" for c in d[0])


def world(seed, depth):
    """The four items of a world, or None when its last hop has no near-duplicate row."""
    base = E.gen_f2(seed, depth)
    trap = base["meta"]["traps"].get("near_duplicate")
    if trap is None:
        return None
    prompt, right = base["prompt"], base["answer"]
    intro, rows, start, rels = _parse(prompt)
    table = {(s, rel): o for s, rel, o in rows}
    chain = [start]
    for rel in rels:
        chain.append(table[(chain[-1], rel)])
    path = {(chain[i], rel) for i, rel in enumerate(rels)}
    twin = [(s, rel) for (s, rel), o in table.items() if o == trap and rel == rels[-1] and _near(s, chain[-2])]
    if len(twin) != 1 or len(set(chain)) != len(chain):
        return None
    last = (chain[-2], rels[-1])
    other = {last: trap, twin[0]: right}
    swapped = [(s, rel, other.get((s, rel), o)) for s, rel, o in rows]

    near = {n for n in {x for r in rows for x in (r[0], r[2])} if any(_near(n, c) for c in chain)}
    fixed = {k for k in table if k in path or k[0] in chain or k[0] in near}
    r = E._rng("nearnames.noise", seed, depth)
    dealt = dict(table)
    for rel in sorted({k[1] for k in table}):
        keys = [k for k in table if k[1] == rel and k not in fixed]
        for _ in range(20):
            objects = [table[k] for k in keys]
            r.shuffle(objects)
            if all(k[0] != o for k, o in zip(keys, objects)):
                dealt.update(zip(keys, objects))
                break
    noisy = [(s, rel, dealt[(s, rel)]) for s, rel, _ in rows]
    r.shuffle(noisy)

    traps = dict(base["meta"]["traps"])
    swap_traps = dict(traps, near_duplicate=right)
    ask = ("%s\n\n%s\n\nAnswer each lookup below independently: for each line \"subject | relation\", find the row with that subject and "
           "relation and give its object.\n%s\n\nGive the %d objects in this order as a comma-separated list in square brackets (exact names)."
           % (intro, "\n".join(" | ".join(x) for x in rows), "\n".join("%d. %s | %s" % (i + 1, chain[i], rel) for i, rel in enumerate(rels)), depth))
    cut = len(E.SUFFIX)
    out = []
    for variant, body, answer, atype, tr in (
            ("orig", prompt[:-cut], right, "str", traps),
            ("swap", _text(prompt[:-cut], swapped), trap, "str", swap_traps),
            ("noise", _text(prompt[:-cut], noisy), right, "str", traps),
            ("split", ask, chain[1:], "list_str", {"near_duplicate": chain[1:-1] + [trap]})):
        it = E._item("F2n." + variant, seed, depth, body, answer, atype, tr, variant=variant, world="d%02d-s%d" % (depth, seed),
                     n_rows=len(rows), near=len(near), set_version=VERSION)
        check(it, chain)
        out.append(it)
    return out


def solve(item):
    """The answer worked out from the prompt's text alone."""
    if item["meta"]["variant"] == "split":
        return E._solve_f2c_indep(item["prompt"])
    return E._solve_f2(item["prompt"])


def check(item, chain):
    if solve(item) != item["answer"]:
        raise RuntimeError("%s: the text does not give the stored answer" % item["id"])
    names = {E._norm_str(x) for r in _rows(item) for x in (r[0], r[2])}
    for name in ([item["answer"]] if isinstance(item["answer"], str) else item["answer"]) + chain[1:]:
        if E._norm_str(name) not in names:
            raise RuntimeError("%s: %s is not in the table" % (item["id"], name))


def _rows(item):
    return [tuple(x.split(" | ")) for x in item["prompt"].split("\n\n")[1].split("\n")]


def build(heldout=False):
    items = []
    for depth in DEPTHS:
        seed, got = SEED0[heldout], 0
        while got < PER_DEPTH:
            w = world(seed, depth)
            seed += 1
            if w:
                items += w
                got += 1
    return items


def worlds(items):
    by = {}
    for it in items:
        w = by.setdefault(it["meta"]["world"], {})
        if it["meta"]["variant"] in w:
            raise ValueError("%s twice" % it["id"])
        w[it["meta"]["variant"]] = it
    for k, w in by.items():
        if set(w) != set(VARIANTS):
            raise ValueError("%s: variants %s" % (k, sorted(w)))
        if w["orig"]["answer"] != w["swap"]["meta"]["traps"]["near_duplicate"] or w["swap"]["answer"] != w["orig"]["meta"]["traps"]["near_duplicate"]:
            raise ValueError("%s: orig and swap are not a pair" % k)
        if w["orig"]["answer"] != w["noise"]["answer"] or w["split"]["answer"][-1] != w["orig"]["answer"]:
            raise ValueError("%s: answers of the variants disagree" % k)
        for it in w.values():
            if solve(it) != it["answer"]:
                raise ValueError("%s: wrong stored answer" % it["id"])
    return by


def score(items, runs):
    """Per variant and per world; a missing, doubled or foreign result is an error, never a pass."""
    by, seen = worlds(items), {}
    ids = {it["id"] for it in items}
    for r in runs:
        if r["id"] not in ids or r["id"] in seen:
            raise ValueError("%s: not in the set, or twice" % r["id"])
        seen[r["id"]] = r
    if len(seen) != len(ids):
        raise ValueError("%d of %d items have no result" % (len(ids) - len(seen), len(ids)))
    out = {}
    for part, deep in (("depth 2-6", False), ("depth 8", True)):
        ws = [w for w in by.values() if (w["orig"]["depth"] == 8) == deep]
        t = {"worlds": len(ws), "passed": dict.fromkeys(VARIANTS, 0), "error": dict.fromkeys(VARIANTS, 0), "to_near_name": dict.fromkeys(VARIANTS, 0),
             "world_all_right": 0, "pair_right": 0, "same_name_in_pair": 0, "chain_only": 0, "row_misread": 0, "place": 0}
        for w in ws:
            ok, said = {}, {}
            for v, it in w.items():
                r = seen[it["id"]]
                text = r["tail"]
                g = "error" if r["status"] != 200 or r.get("finish") not in ("stop", None) else E.grade(it, text)
                if g != "error" and g != r["grade"]:
                    raise ValueError("%s: graded %s, the answer reads %s" % (it["id"], r["grade"], g))
                ok[v] = g == "pass"
                t["passed"][v] += ok[v]
                t["error"][v] += g == "error"
                a = E.extract_answer(text) if g != "error" else None
                try:
                    said[v] = None if a is None else E.parse_value(a, it["meta"]["atype"])
                except ValueError:
                    said[v] = None
                near = E.norm_ref(it["meta"]["traps"]["near_duplicate"], it["meta"]["atype"])
                t["to_near_name"][v] += not ok[v] and said[v] is not None and (said[v] == near if isinstance(near, str) else said[v][-1:] == near[-1:])
            t["world_all_right"] += all(ok.values())
            t["pair_right"] += ok["orig"] and ok["swap"]
            t["same_name_in_pair"] += said["orig"] is not None and said["orig"] == said["swap"]
            t["chain_only"] += not ok["orig"] and ok["split"]
            t["row_misread"] += not ok["split"]
            t["place"] += ok["orig"] != ok["noise"]
        out[part] = t
    return out


def template(items):
    return {"schema": "nearnames.result.v1", "set_version": VERSION, "items_sha256": E.items_full_hash(items), "status": "NOT_RUN",
            "engine": None, "settings": None, "mode": None, "result": None}


def _fake(items, answer):
    out = []
    for it in items:
        text = "ANSWER: " + E.format_answer(answer(it), it["meta"]["atype"])
        out.append({"id": it["id"], "status": 200, "finish": "stop", "tail": text[-200:], "grade": E.grade(it, text)})
    return out


def _refused(f, *a):
    try:
        f(*a)
    except ValueError:
        return True
    return False


def selftest():
    dev, held = build(), build(True)
    assert len(dev) == len(held) == 4 * PER_DEPTH * len(DEPTHS) == 192
    assert E.items_full_hash(dev) == E.items_full_hash(build())
    # No world, and no set of names, is shared between the two sets, or with F2 at the seeds used before.
    tables = lambda items: {it["prompt"].split("\n\n")[1] for it in items}
    assert not tables(dev) & tables(held)
    old = {E.gen_f2(s, d)["prompt"].split("\n\n")[1] for d in (3, 5, 8) for s in range(16, 80)}
    assert not (tables(dev) | tables(held)) & old
    for items in (dev, held):
        for w in worlds(items).values():
            a, b, c = (_rows(w[v]) for v in ("orig", "swap", "noise"))
            assert sum(x != y for x, y in zip(a, b)) == 2 and sorted(x[:2] for x in a) == sorted(x[:2] for x in c)
            assert len(w["orig"]["prompt"]) == len(w["swap"]["prompt"]) and a != c
            assert _rows(w["split"]) == a
            assert max(len("ANSWER: " + E.format_answer(it["answer"], it["meta"]["atype"])) for it in w.values()) <= 200
    # The scorer: all right, always the near name, the same name on both sides of a pair, a chain that fails.
    right = score(dev, _fake(dev, lambda it: it["answer"]))
    assert [right[k]["world_all_right"] for k in ("depth 2-6", "depth 8")] == [40, 8] and right["depth 2-6"]["pair_right"] == 40
    near = score(dev, _fake(dev, lambda it: it["meta"]["traps"]["near_duplicate"]))["depth 2-6"]
    assert near["passed"] == dict.fromkeys(VARIANTS, 0) and near["to_near_name"] == dict.fromkeys(VARIANTS, 40)
    stuck = score(dev, _fake(dev, lambda it: it["meta"]["traps"]["near_duplicate"] if it["meta"]["variant"] == "swap" else it["answer"]))["depth 2-6"]
    assert stuck["same_name_in_pair"] == 40 and stuck["pair_right"] == 0 and stuck["passed"]["orig"] == 40
    chain = score(dev, _fake(dev, lambda it: it["answer"] if it["meta"]["variant"] == "split" else it["meta"]["traps"]["one_hop_short"]))["depth 2-6"]
    assert chain["chain_only"] == 40 and chain["row_misread"] == 0 and chain["to_near_name"]["orig"] == 0
    cut = _fake(dev, lambda it: it["answer"])
    cut[0]["finish"] = "length"
    assert score(dev, cut)["depth 2-6"]["error"]["orig"] == 1
    # Refused: a missing variant, a missing or doubled or foreign result, a wrong stored answer, an exchanged pair, a grade that does not hold.
    good = _fake(dev, lambda it: it["answer"])
    assert _refused(score, dev[1:], good[1:]) and _refused(score, dev, good[1:]) and _refused(score, dev, good + good[:1])
    assert _refused(score, dev, good[1:] + [dict(good[0], id="F2n.orig-d02-s1")])
    assert _refused(score, dev, [dict(good[0], tail="ANSWER: Nowhere")] + good[1:])
    wrong = json.loads(json.dumps(dev))
    wrong[0]["answer"] = wrong[0]["meta"]["traps"]["near_duplicate"]
    assert _refused(worlds, wrong)
    mixed = json.loads(json.dumps(dev))
    mixed[1], mixed[5] = dict(mixed[5], meta=dict(mixed[5]["meta"], world=mixed[1]["meta"]["world"])), dict(mixed[1], meta=dict(mixed[1]["meta"], world=mixed[5]["meta"]["world"]))
    assert _refused(worlds, mixed)
    print("selftest ok: dev %s heldout %s" % (E.items_full_hash(dev)[:16], hashlib.sha256(E.items_full_hash(held).encode()).hexdigest()[:16]))


def main(argv):
    if argv[:1] == ["selftest"]:
        return selftest()
    if argv[:1] == ["build"] and "--out" in argv:
        items = build("--heldout" in argv)
        worlds(items)
        E.write_jsonl(argv[argv.index("--out") + 1], items)
        return print(len(items), E.items_full_hash(items))
    if argv[:1] in (["score"], ["template"]):
        items = E.read_jsonl(argv[1])
        res = score(items, E.read_jsonl(argv[2])) if argv[0] == "score" else template(items)
        return print(json.dumps(res, indent=1))
    raise SystemExit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])

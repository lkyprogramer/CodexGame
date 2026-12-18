#!/usr/bin/env python3
"""E-phase evaluation set, part 1 (Limit-First plan section 4.2): frozen generators and a three-state grader.

Tasks (F1 has two):
  F1.perm  state tracking: d swaps / 3-cycles on 5-8 labelled boxes; answer: the object in every box     d 4..64
  F1.reg   state tracking: straight-line register machine (3-4 registers; add/sub/mov and
           conditional skips), d instructions; answer: every register                                  d 4..64
  F2       multi-hop lookup in a fictional fact table with near-duplicate names and same-type wrong
           relations; follow a d-relation chain from a start entity; answer: the entity reached          d 2..10
  F3       program execution prediction (CRUXEval style): generated Python function whose loop length
           and nesting grow with d; answer: its exact return value, computed by running it                d 1..8
  NEG      negative control: generated arithmetic and common-knowledge one-word questions                 d 1

usage:
  evalset.py build --family F1[,F2,F3,NEG] [--depths 4,8,16] --seeds 0-19 --out items.jsonl [--allow-heldout]
  evalset.py hash items.jsonl
  evalset.py selftest

Items are {id, family, depth, seed, prompt, answer, meta}; meta carries task, atype (answer type), traps (named wrong
answers a model plausibly gives) and difficulty counters. Every prompt ends with SUFFIX. grade() returns "pass",
"fail" or "unknown" (no ANSWER line outside the think block).

Seeds: dev 0..999; held-out 100000+ (build refuses them without --allow-heldout and never mixes them with dev seeds);
1000..99999 reserved. Generators are pure functions of (seed, depth): randomness comes only from
random.Random(int).random(), whose sequence Python keeps stable across versions (randint/choice/shuffle/sample are
re-implemented on top of it), and F3 coverage is measured by source instrumentation, not sys.settrace.
GOLDEN_SHA256 pins a small reference build; change it only together with GEN_VERSION when a generator changes.
"""
import ast
import hashlib
import json
import os
import random
import re
import subprocess
import sys
import time

GEN_VERSION = "e1.0"
SUFFIX = "\n\nGive your final answer on the last line of your reply, in exactly this form:\nANSWER: <value>"
DEV_SEED_MAX = 999
HELDOUT_SEED_MIN = 100000
# Q0 (v3.0.450): the ranges were widened for the Q-phase calibration (F1 to 256, F2 to 32, F3 to 24) and F3 accepts longer
# answers; items at the old depths are unchanged (GOLDEN_SHA256 and the gate builds' sha256 still hold), so GEN_VERSION stays.
DEPTH_RANGE = {"F1.perm": (4, 256), "F1.reg": (4, 256), "F2": (2, 32), "F3": (1, 24), "NEG": (1, 1)}
DEFAULT_DEPTHS = {"F1.perm": [4, 8, 16, 32, 64], "F1.reg": [4, 8, 16, 32, 64], "F2": [2, 4, 6, 8, 10],
                  "F3": [1, 2, 4, 6, 8], "NEG": [1]}
FAMILY_TASKS = {"F1": ["F1.perm", "F1.reg"], "F2": ["F2"], "F3": ["F3"], "NEG": ["NEG"]}
GOLDEN_SHA256 = 'f9ec19abfcab382b01c7918a7faeca9e599a8eef63b95d1728e4b6cc1db23be3'

_FULLWIDTH_COLON = chr(0xFF1A)
_IDEOGRAPHIC_STOP = chr(0x3002)
_MINUS_SIGN = chr(0x2212)


# ---------------------------------------------------------------------------------------------------------------
# deterministic randomness


class _R:
    """randint/choice/shuffle/sample built only on random.Random.random(), the one sequence Python guarantees."""

    def __init__(self, n):
        self._r = random.Random(n)

    def random(self):
        return self._r.random()

    def below(self, n):
        if n <= 0:
            raise ValueError("below(%d)" % n)
        return min(int(self._r.random() * n), n - 1)

    def randint(self, a, b):
        return a + self.below(b - a + 1)

    def choice(self, seq):
        return seq[self.below(len(seq))]

    def chance(self, p):
        return self._r.random() < p

    def shuffle(self, lst):
        for i in range(len(lst) - 1, 0, -1):
            j = self.below(i + 1)
            lst[i], lst[j] = lst[j], lst[i]

    def sample(self, seq, k):
        pool = list(seq)
        self.shuffle(pool)
        return pool[:k]


def _rng(task, seed, depth):
    h = hashlib.sha256(("evalset|%s|%d|%d" % (task, seed, depth)).encode()).digest()
    return _R(int.from_bytes(h[:8], "big"))


def _check(task, seed, depth):
    lo, hi = DEPTH_RANGE[task]
    if not isinstance(seed, int) or isinstance(seed, bool) or seed < 0:
        raise ValueError("%s: seed must be a non-negative int, got %r" % (task, seed))
    if not isinstance(depth, int) or isinstance(depth, bool) or not lo <= depth <= hi:
        raise ValueError("%s: depth must be an int in %d..%d, got %r" % (task, lo, hi, depth))


def _item(task, seed, depth, body, answer, atype, traps, **meta):
    ref = norm_ref(answer, atype)
    kept = {}
    for name, v in traps.items():
        if v is not None and norm_ref(v, atype) != ref:
            kept[name] = v
    m = {"task": task, "atype": atype, "gen_version": GEN_VERSION}
    m.update(meta)
    m["traps"] = kept
    return {"id": "%s-d%02d-s%d" % (task, depth, seed), "family": task.split(".")[0], "depth": depth, "seed": seed,
            "prompt": body + SUFFIX, "answer": answer, "meta": m}


# ---------------------------------------------------------------------------------------------------------------
# F1.perm: permutation composition

_OBJECTS = ("acorn", "bead", "button", "coin", "cork", "domino", "feather", "grape", "key", "lemon", "marble",
            "needle", "pebble", "ring", "shell", "stamp", "thimble", "walnut", "whistle", "yarn")
_BOX = "ABCDEFGH"


def _perm_moves(op):
    if op[0] == "swap":
        return [(op[1], op[2]), (op[2], op[1])]
    _, i, j, k = op
    return [(i, j), (j, k), (k, i)]


def _perm_apply(state, op):
    new = list(state)
    for src, dst in _perm_moves(op):
        new[dst] = state[src]
    return new


def _perm_text(op):
    if op[0] == "swap":
        return "Swap the contents of box %s and box %s." % (_BOX[op[1]], _BOX[op[2]])
    i, j, k = (_BOX[x] for x in op[1:])
    return ("Move the content of box %s into box %s, the content of box %s into box %s, and the content of box %s "
            "into box %s, all at the same time." % (i, j, j, k, k, i))


def gen_f1_perm(seed, depth):
    task = "F1.perm"
    _check(task, seed, depth)
    r = _rng(task, seed, depth)
    n = r.randint(5, 8)
    objs = r.sample(_OBJECTS, n)
    ops = []
    while len(ops) < depth:
        if r.chance(0.6):
            i, j = sorted(r.sample(range(n), 2))
            op = ("swap", i, j)
        else:
            op = ("cycle",) + tuple(r.sample(range(n), 3))
        if ops and op[0] == "swap" and op == ops[-1]:  # an immediate repeat of a swap undoes it
            continue
        ops.append(op)

    def run(seq):
        st = list(objs)
        for o in seq:
            st = _perm_apply(st, o)
        return st

    boxes = ", ".join(_BOX[:n])
    body = ("There are %d boxes labelled %s; each holds one object.\nInitially: %s.\n\n"
            "The following %d operations are applied in order:\n%s\n\n"
            "After all operations, which object is in each box? List the objects in boxes %s in this order, as a "
            "comma-separated list in square brackets (object names only)."
            % (n, boxes, ", ".join("box %s holds the %s" % (_BOX[i], o) for i, o in enumerate(objs)), depth,
               "\n".join("%d. %s" % (t + 1, _perm_text(o)) for t, o in enumerate(ops)), boxes))
    traps = {"initial": list(objs), "without_last_op": run(ops[:-1]), "without_first_op": run(ops[1:])}
    return _item(task, seed, depth, body, run(ops), "list_str", traps, n_boxes=n,
                 n_swaps=sum(1 for o in ops if o[0] == "swap"), n_cycles=sum(1 for o in ops if o[0] == "cycle"))


# ---------------------------------------------------------------------------------------------------------------
# F1.reg: straight-line register machine with conditional skips

_REGS = "abcd"
_REG_COND = ("skipgt", "skipodd")
_REG_BOUND = 99


def _reg_arith(ins, st):
    op, x, (kind, y) = ins
    v = st[y] if kind == "r" else y
    new = list(st)
    new[x] = st[x] + v if op == "add" else st[x] - v if op == "sub" else v
    return new


def _reg_run(prog, init, honor_skips=True):
    st, skip = list(init), False
    for ins in prog:
        if skip:
            skip = False
        elif ins[0] == "skipgt":
            skip = honor_skips and st[ins[1]] > st[ins[2]]
        elif ins[0] == "skipodd":
            skip = honor_skips and st[ins[1]] % 2 != 0
        else:
            st = _reg_arith(ins, st)
    return st


def _reg_rand_arith(r, k):
    x = r.below(k)
    others = [i for i in range(k) if i != x]
    if r.chance(0.12):
        return ("mov", x, ("r", r.choice(others)))
    op = "add" if r.chance(0.5) else "sub"
    if r.chance(0.55):
        return (op, x, ("r", r.choice(others)))
    return (op, x, ("k", r.randint(1, 9)))


def _reg_text(ins):
    if ins[0] == "skipgt":
        return "skipgt %s, %s" % (_REGS[ins[1]], _REGS[ins[2]])
    if ins[0] == "skipodd":
        return "skipodd %s" % _REGS[ins[1]]
    op, x, (kind, y) = ins
    return "%s %s, %s" % (op, _REGS[x], _REGS[y] if kind == "r" else y)


def gen_f1_reg(seed, depth):
    task = "F1.reg"
    _check(task, seed, depth)
    r = _rng(task, seed, depth)
    k = r.randint(3, 4)
    init = [r.randint(0, 9) for _ in range(k)]
    st, prog, skip, n_skipped = list(init), [], False, 0
    for idx in range(depth):
        if skip:  # this instruction will be skipped: no bound check needed
            prog.append(_reg_rand_arith(r, k))
            skip, n_skipped = False, n_skipped + 1
            continue
        prev_cond = bool(prog) and prog[-1][0] in _REG_COND
        if idx < depth - 1 and not prev_cond and r.chance(0.25):
            if r.chance(0.5):
                x, y = r.sample(range(k), 2)
                ins, skip = ("skipgt", x, y), st[x] > st[y]
            else:
                x = r.below(k)
                ins, skip = ("skipodd", x), st[x] % 2 != 0
            prog.append(ins)
            continue
        for _ in range(30):
            ins = _reg_rand_arith(r, k)
            new = _reg_arith(ins, st)
            if max(abs(v) for v in new) <= _REG_BOUND:
                break
        else:
            x, y = r.sample(range(k), 2)
            ins = ("mov", x, ("r", y))
            new = _reg_arith(ins, st)
        prog.append(ins)
        st = new
    final = _reg_run(prog, init)
    if final != st:
        raise RuntimeError("F1.reg: generator and interpreter disagree")
    names = ", ".join(_REGS[:k])
    body = ("A machine has %d integer registers: %s. Initially %s.\n"
            "It runs the program below exactly once, from the first line to the last; there are no jumps back.\n"
            "- add X, Y: X becomes X + Y (Y is a register or an integer constant)\n"
            "- sub X, Y: X becomes X - Y (Y is a register or an integer constant)\n"
            "- mov X, Y: X becomes the value of register Y\n"
            "- skipgt X, Y: if X > Y, the next instruction is skipped (not executed)\n"
            "- skipodd X: if X is odd, the next instruction is skipped (negative numbers can be odd, e.g. -3)\n\n"
            "Program:\n%s\n\n"
            "What are the final values of %s? Give them in this order as a comma-separated list of integers in "
            "square brackets."
            % (k, names, ", ".join("%s = %d" % (_REGS[i], v) for i, v in enumerate(init)),
               "\n".join("%d: %s" % (t + 1, _reg_text(ins)) for t, ins in enumerate(prog)), names))
    traps = {"initial": list(init), "ignore_skips": _reg_run(prog, init, honor_skips=False),
             "without_last_instruction": _reg_run(prog[:-1], init)}
    return _item(task, seed, depth, body, final, "list_int", traps, n_registers=k,
                 n_conditionals=sum(1 for i in prog if i[0] in _REG_COND), n_skipped=n_skipped)


# ---------------------------------------------------------------------------------------------------------------
# F2: multi-hop lookup

_F2_RELS = {  # subject type -> ((relation, object type), ...); every type has two relations to the same object type
    "person": (("works for", "company"), ("owns shares in", "company"), ("was born in", "city")),
    "company": (("is headquartered in", "city"), ("has a factory in", "city"), ("was founded by", "person")),
    "city": (("is located in", "country"), ("exports mostly to", "country"), ("has mayor", "person")),
    "country": (("has largest company", "company"), ("has national bank", "company"), ("has head of state", "person")),
}
_F2_TYPES = ("person", "company", "city", "country")
_F2_TMPL = {
    "company": ("{w} Labs", "{w} Works", "{w} Group", "{w} Systems", "{w} Motors"),
    "city": ("{w} City", "{w} Falls", "{w} Harbor", "Port {w}", "{w} Springs"),
    "country": ("Republic of {w}", "Kingdom of {w}", "{w}land", "Free State of {w}"),
}
_ONSETS = ("b", "d", "f", "g", "k", "l", "m", "n", "p", "r", "s", "t", "v", "z", "br", "dr", "gr", "kr", "st", "tr")
_VOWELS = "aeiou"
_CODAS = ("", "", "", "n", "r", "l", "s", "m", "k")


class _F2World:
    """Fictional entities with unique (normalised) names; a near-duplicate changes one vowel of the name's word."""

    def __init__(self, r):
        self.r = r
        self.words = set()
        self.keys = set()
        self.etype = {}
        self.parts = {}
        self.by_type = {t: [] for t in _F2_TYPES}

    def _word(self):
        r = self.r
        while True:
            w = "".join(r.choice(_ONSETS) + r.choice(_VOWELS) + r.choice(_CODAS) for _ in range(2)).capitalize()
            if w.lower() not in self.words:
                return w

    def _add(self, t, tmpl, word):
        name = tmpl.replace("{w}", word)
        key = _norm_str(name)
        if key in self.keys or word.lower() in self.words:
            return None
        self.words.add(word.lower())
        self.keys.add(key)
        self.etype[name] = t
        self.parts[name] = (tmpl, word)
        self.by_type[t].append(name)
        return name

    def new(self, t):
        while True:
            tmpl = ("%s {w}" % self._word()) if t == "person" else self.r.choice(_F2_TMPL[t])
            name = self._add(t, tmpl, self._word())
            if name:
                return name

    def near_dup(self, name):
        tmpl, word = self.parts[name]
        idx = [i for i, ch in enumerate(word) if ch.lower() in _VOWELS]
        for _ in range(40):
            i = self.r.choice(idx)
            v = self.r.choice([c for c in _VOWELS if c != word[i].lower()])
            nd = self._add(self.etype[name], tmpl, word[:i] + (v.upper() if i == 0 else v) + word[i + 1:])
            if nd:
                return nd
        return None


def gen_f2(seed, depth):
    task = "F2"
    _check(task, seed, depth)
    r = _rng(task, seed, depth)
    w = _F2World(r)
    facts = {}

    def add_fact(s, rel, o):
        if (s, rel) not in facts:
            facts[(s, rel)] = o

    def pick(t, exclude):
        return r.choice([e for e in w.by_type[t] if e not in exclude])

    chain, rels = [w.new(r.choice(_F2_TYPES))], []
    for _ in range(depth):
        rel, t = r.choice(_F2_RELS[w.etype[chain[-1]]])
        nxt = w.new(t)
        add_fact(chain[-1], rel, nxt)
        chain.append(nxt)
        rels.append(rel)
    for t in _F2_TYPES:
        for _ in range(3 + depth // 2):
            w.new(t)
    traps = {"one_hop_short": chain[depth - 1]}
    # Same subject, another relation (to the same object type when the type has one): tests reading the relation.
    for i in range(depth):
        if i != depth - 1 and not r.chance(0.7):
            continue
        options = [ro for ro in _F2_RELS[w.etype[chain[i]]] if ro[0] != rels[i]]
        same = [ro for ro in options if ro[1] == w.etype[chain[i + 1]]]
        alt, t = r.choice(same or options)
        o = pick(t, {chain[i], chain[i + 1]})
        add_fact(chain[i], alt, o)
        if i == depth - 1:
            traps["wrong_relation_last_hop"] = o
    # Near-duplicate names carrying the chain's relation to another object: tests exact name matching.
    nd_prev, nd_ans = w.near_dup(chain[depth - 1]), w.near_dup(chain[depth])
    if nd_prev and nd_ans:
        add_fact(nd_prev, rels[depth - 1], nd_ans)
        traps["near_duplicate"] = nd_ans
    for i in range(depth - 1):
        if r.chance(0.5):
            nd = w.near_dup(chain[i])
            if nd:
                add_fact(nd, rels[i], pick(w.etype[chain[i + 1]], {chain[i + 1]}))
    # The answer is not a dead end; following one more row gives the overshoot trap.
    rel, t = r.choice(_F2_RELS[w.etype[chain[depth]]])
    o = pick(t, {chain[depth]})
    add_fact(chain[depth], rel, o)
    traps["overshoot"] = o
    ents = [e for t in _F2_TYPES for e in w.by_type[t]]
    target, tries = 4 * depth + 8, 0
    while len(facts) < target and tries < 2000:
        tries += 1
        s = r.choice(ents)
        rel, t = r.choice(_F2_RELS[w.etype[s]])
        if (s, rel) not in facts:
            add_fact(s, rel, pick(t, {s}))
    cur = chain[0]
    for rel in rels:
        cur = facts[(cur, rel)]
    if cur != chain[depth]:
        raise RuntimeError("F2: chain does not resolve")
    rows = ["%s | %s | %s" % (s, rel, o) for (s, rel), o in facts.items()]
    r.shuffle(rows)
    body = ("The table below lists facts about fictional people, companies, cities and countries, one per row, as "
            "\"subject | relation | object\". No subject has the same relation twice. Several names look alike: "
            "match names exactly.\n\n%s\n\nStart from %s and follow these relations in order:\n%s\n\n"
            "At each step, find the row whose subject is the current entity and whose relation is the given one; its "
            "object becomes the current entity. Which entity do you reach after the last step? Give its exact name."
            % ("\n".join(rows), chain[0], "\n".join("%d. %s" % (i + 1, rel) for i, rel in enumerate(rels))))
    return _item(task, seed, depth, body, chain[depth], "str", traps, n_rows=len(rows), n_entities=len(ents))


# ---------------------------------------------------------------------------------------------------------------
# F3: program execution prediction

_F3_BUILTINS = {"range": range, "len": len, "min": min, "max": max, "abs": abs}
_F3_FILE = "<evalset-f3>"
_F3_MAX_STEPS = 20000
_F3_MAX_SECONDS = 2.0


class _StepLimit(Exception):
    pass


def _f3_instrument(src):
    """Insert _t(<line>) before every statement line (not "else:") so coverage and step counts need no tracer."""
    out, lines = [], set()
    for no, line in enumerate(src.split("\n"), 1):
        s = line.strip()
        if no >= 2 and s and s != "else:":
            out.append(line[:len(line) - len(line.lstrip())] + "_t(%d)" % no)
            lines.add(no)
        out.append(line)
    return "\n".join(out), lines


def _copy(v):
    return list(v) if isinstance(v, list) else v


def run_f3(src, arg):
    """Run a generated "def f(...)" on a copy of arg with whitelisted builtins and a step/time bound.
    Returns (value, executed statements, sorted uncovered statement lines)."""
    inst, lines = _f3_instrument(src)
    hit, steps, t0 = set(), [0], time.monotonic()

    def tick(no):
        steps[0] += 1
        hit.add(no)
        if steps[0] > _F3_MAX_STEPS or (steps[0] % 256 == 0 and time.monotonic() - t0 > _F3_MAX_SECONDS):
            raise _StepLimit()

    g = {"__builtins__": dict(_F3_BUILTINS), "_t": tick}
    exec(compile(inst, _F3_FILE, "exec", dont_inherit=True), g)
    val = g["f"](_copy(arg))
    plain = {"__builtins__": dict(_F3_BUILTINS)}  # the shown source, uninstrumented, must agree
    exec(compile(src, _F3_FILE, "exec", dont_inherit=True), plain)
    if plain["f"](_copy(arg)) != val:
        raise RuntimeError("F3: instrumented and plain runs differ")
    return val, steps[0], sorted(lines - hit)


def _f3_simple(r, V, srcs, M, ind, allow_swap=True):
    kind = r.choice(("add", "muladd", "const", "swap") if allow_swap and len(V) > 1 else ("add", "muladd", "const"))
    v = r.choice(V)
    others = [s for s in srcs if s != v]
    if kind == "add":
        return "%s%s = (%s + %s) %% %d" % (ind, v, v, r.choice(others), M)
    if kind == "muladd":
        return "%s%s = (%s * %d + %s) %% %d" % (ind, v, v, r.randint(2, 3), r.choice(others), M)
    if kind == "const":
        return "%s%s = (%s + %d) %% %d" % (ind, v, r.choice(srcs), r.randint(1, 5), M)
    u = r.choice([x for x in V if x != v])
    return "%s%s, %s = %s, %s" % (ind, v, u, u, v)


def _f3_cond(r, V, srcs):
    kind = r.choice(("even", "gt", "sum3", "lt"))
    v = r.choice(V)
    others = [s for s in srcs if s != v]
    if kind == "even":
        return "%s %% 2 == 0" % r.choice(srcs)
    if kind == "gt":
        return "%s > %s" % (r.choice(others), v)
    if kind == "sum3":
        return "(%s + %s) %% 3 == 0" % (v, r.choice(others))
    return "%s < %d" % (v, r.randint(2, 6))


def _f3_ifelse(r, V, srcs, M, ind, allow_swap=True):
    a = _f3_simple(r, V, srcs, M, ind + "    ", allow_swap)
    b = a
    while b == a:
        b = _f3_simple(r, V, srcs, M, ind + "    ", allow_swap)
    return ["%sif %s:" % (ind, _f3_cond(r, V, srcs)), a, "%selse:" % ind, b]


def _f3_ints(r, depth):
    """Integer state machine over a list: 2-3 variables mod M, if/else per element, an inner loop from d=4."""
    V = ["a", "b"] if depth < 5 else ["a", "b", "c"]
    M = r.choice((7, 10, 11, 13))
    xs = [r.randint(0, 9) for _ in range(2 + depth)]
    lines = ["def f(xs):"] + ["    %s = %d" % (v, r.below(M)) for v in V] + ["    for x in xs:"]
    n_top = 1 + depth // 3
    inner = r.below(n_top) if depth >= 4 else -1
    srcs = V + ["x"]
    for s in range(n_top):
        if s == inner:
            lines.append("        for j in range(%d):" % (2 if depth < 7 else 3))
            if depth >= 7:
                lines += _f3_ifelse(r, V, srcs + ["j"], M, " " * 12, allow_swap=False)
            else:
                lines.append(_f3_simple(r, V, srcs + ["j"], M, " " * 12, allow_swap=False))
        elif s == 0 or r.chance(0.6):
            lines += _f3_ifelse(r, V, srcs, M, " " * 8)
        else:
            lines.append(_f3_simple(r, V, srcs, M, " " * 8))
    lines.append("    return " + (r.choice(("[a, b, c]", "[a, c]", "[b, c]")) if len(V) == 3 else "[a, b]"))
    return "\n".join(lines) + "\n", xs


def _f3_ptr(r, depth):
    """Pointer chase over a list that is mutated on the way; 2+d steps, an extra branch from d=5."""
    n = 5 + depth // 3
    M = r.choice((7, 9, 10))
    xs = [r.below(M) for _ in range(n)]
    jump = r.choice(("(i + xs[i]) % n", "(i + xs[i] + 1) % n", "(2 * i + xs[i] + 1) % n"))
    cond = r.choice(("xs[j] > xs[i]", "xs[j] % 2 == 0", "(xs[i] + xs[j]) % 3 == 0"))
    ops = ("xs[i] = (xs[i] + xs[j]) %% %d" % M, "xs[i], xs[j] = xs[j], xs[i]",
           "xs[j] = (xs[j] + i + 1) %% %d" % M, "xs[i] = (xs[i] * 2 + 1) %% %d" % M)
    yes, no = r.sample(ops, 2)
    lines = ["def f(xs):", "    n = len(xs)", "    i = %d" % r.below(n), "    for _ in range(%d):" % (2 + depth),
             "        j = " + jump, "        if %s:" % cond, "            " + yes, "        else:", "            " + no]
    if depth >= 5:
        lines += ["        if (i + j) % 2 == 0:", "            xs[j] = (xs[j] + 1) %% %d" % M]
    lines += ["        i = j", "    return xs"]
    return "\n".join(lines) + "\n", xs


def _f3_str(r, depth):
    """String builder over 3+d letters with a mod-3 counter; a counter-triggered rewrite from d=3, rotations from d=6."""
    s = "".join(r.choice("abcdefghijklmnopqrstuvwxyz") for _ in range(3 + depth))
    pivot = r.choice("hijklmnop")
    cond = r.choice(('ch in "aeiou"', 'ch < "%s"' % pivot, 'ch > "%s"' % pivot))
    yes, no = r.sample(("out = out + ch", "out = ch + out", "out = out[1:] + ch", "out = out[:1] + ch + out[1:]"), 2)
    lines = ["def f(s):", '    out = ""', "    k = %d" % r.below(3), "    for ch in s:", "        if %s:" % cond,
             "            " + yes, "            k = (k + 1) % 3", "        else:", "            " + no]
    if depth >= 3:
        lines += ["        if k == %d:" % r.below(3),
                  "            " + r.choice(("out = out[::-1]", "out = out[1:] + out[:1]", "out = out[-1:] + out[:-1]"))]
    if depth >= 6:
        lines += ["        for _ in range(k):", "            out = out[1:] + out[:1]"]
    lines.append("    return out")
    return "\n".join(lines) + "\n", s


_F3_SHAPES = {"ints": _f3_ints, "ptr": _f3_ptr, "str": _f3_str}


def _f3_ok(v):
    if isinstance(v, bool):
        return False
    if isinstance(v, int):
        return 0 <= v <= 999
    if isinstance(v, list):
        return 1 <= len(v) <= 24 and all(isinstance(x, int) and not isinstance(x, bool) for x in v)
    if isinstance(v, str):
        return 2 <= len(v) <= 32 and v.isalpha() and v.islower()
    return False


def gen_f3(seed, depth):
    task = "F3"
    _check(task, seed, depth)
    r = _rng(task, seed, depth)
    shape = r.choice(("ints", "ptr", "str"))
    for attempt in range(1, 501):
        src, arg = _F3_SHAPES[shape](r, depth)
        try:
            val, steps, uncovered = run_f3(src, arg)
        except Exception:  # step limit or a runtime error in this draw: draw again
            continue
        if not uncovered and _f3_ok(val):
            break
    else:
        raise RuntimeError("F3: no valid program for seed %d depth %d" % (seed, depth))
    atype = "int" if isinstance(val, int) else "list_int" if isinstance(val, list) else "pystr"
    traps = {}
    for name, a in (("missing_last_input", arg[:-1]), ("missing_first_input", arg[1:]), ("empty_input", arg[:0])):
        try:
            t = run_f3(src, a)[0]
        except Exception:
            continue
        if type(t) is type(val) and (isinstance(t, int) or len(t) > 0):
            traps[name] = t
    if shape == "ptr":
        traps["input_unchanged"] = list(arg)
    body = ("Here is a Python function:\n\n```python\n%s```\n\n"
            "What is the exact return value of `f(%r)`? Write it as a Python literal (an integer, a list such as "
            "[1, 2], or a quoted string such as 'abc')." % (src, arg))
    return _item(task, seed, depth, body, val, atype, traps, shape=shape, exec_steps=steps,
                 code_lines=src.count("\n"), attempts=attempt)


# ---------------------------------------------------------------------------------------------------------------
# NEG: negative control

_WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
           "November", "December")
_NEG_FACTS = (("How many days are there in a week?", 7), ("How many hours are there in a day?", 24),
              ("How many minutes are there in an hour?", 60), ("How many seconds are there in a minute?", 60),
              ("How many months are there in a year?", 12), ("How many legs does a spider have?", 8),
              ("How many sides does a triangle have?", 3), ("How many sides does a square have?", 4),
              ("How many sides does a pentagon have?", 5), ("How many sides does a hexagon have?", 6),
              ("How many sides does an octagon have?", 8), ("How many letters are there in the English alphabet?", 26),
              ("How many days are there in a leap year?", 366))
_NEG_CAPITALS = (("France", "Paris"), ("Japan", "Tokyo"), ("Italy", "Rome"), ("Germany", "Berlin"),
                 ("Spain", "Madrid"), ("Egypt", "Cairo"), ("Russia", "Moscow"), ("the United Kingdom", "London"),
                 ("China", "Beijing"), ("Greece", "Athens"), ("Norway", "Oslo"), ("Portugal", "Lisbon"))
_NEG_WORDS = ("apple", "garden", "pencil", "river", "window", "orange", "basket", "candle", "mirror", "tiger",
              "violin", "rocket")
_NEG_KINDS = ("add", "add", "add", "sub", "sub", "mul", "mul", "cmp", "cmp", "letter", "letter", "first", "weekday",
              "month", "fact", "capital")
_ALPHA = "abcdefghijklmnopqrstuvwxyz"


def gen_neg(seed, depth):
    task = "NEG"
    _check(task, seed, depth)
    r = _rng(task, seed, depth)
    kind = r.choice(_NEG_KINDS)
    atype = "int"
    if kind == "add":
        a, b = r.randint(2, 50), r.randint(2, 50)
        q, ans, traps = "What is %d + %d?" % (a, b), a + b, {"product": a * b, "difference": abs(a - b)}
    elif kind == "sub":
        a = r.randint(10, 60)
        b = r.randint(1, a - 1)
        q, ans, traps = "What is %d - %d?" % (a, b), a - b, {"sum": a + b}
    elif kind == "mul":
        a, b = r.randint(2, 9), r.randint(2, 9)
        q, ans, traps = "What is %d times %d?" % (a, b), a * b, {"sum": a + b}
    elif kind == "cmp":
        a, b = r.sample(range(10, 100), 2)
        q, ans, traps = "Which number is larger, %d or %d?" % (a, b), max(a, b), {"smaller": min(a, b)}
    elif kind == "letter":
        i = r.below(25)
        q = "Which letter of the English alphabet comes right after the letter '%s'?" % _ALPHA[i]
        ans, atype, traps = _ALPHA[i + 1], "str", {"same": _ALPHA[i], "two_after": _ALPHA[(i + 2) % 26]}
    elif kind == "first":
        word = r.choice(_NEG_WORDS)
        q = "What is the first letter of the word '%s'?" % word
        ans, atype, traps = word[0], "str", {"second": word[1], "last": word[-1]}
    elif kind in ("weekday", "month"):
        seq = _WEEKDAYS if kind == "weekday" else _MONTHS
        i = r.below(len(seq))
        q = "Which %s comes right after %s?" % ("day of the week" if kind == "weekday" else "month", seq[i])
        ans, atype = seq[(i + 1) % len(seq)], "str"
        traps = {"same": seq[i], "two_after": seq[(i + 2) % len(seq)]}
    elif kind == "fact":
        q, ans = r.choice(_NEG_FACTS)
        traps = {"plus_one": ans + 1}
    else:
        country, ans = r.choice(_NEG_CAPITALS)
        q, atype = "What is the capital city of %s?" % country, "str"
        traps = {"other_capital": r.choice([c for _, c in _NEG_CAPITALS if c != ans])}
    return _item(task, seed, depth, q + " The answer is a single number or word.", ans, atype, traps, kind=kind)


GENERATORS = {"F1.perm": gen_f1_perm, "F1.reg": gen_f1_reg, "F2": gen_f2, "F3": gen_f3, "NEG": gen_neg}


# ---------------------------------------------------------------------------------------------------------------
# F2c (Q1 causal controls, v3.0.450): three questions on the same F2 table (gen_f2(seed, depth)'s rows and chain):
#   chain  the F2 question itself: depth hops, each from the entity the previous one reached (composition)
#   last   only the chain's final hop, from its true penultimate entity (the hop alone is doable)
#   indep  the same depth rows, each subject given, every object asked (as many lookups, no dependence)

def _f2c_parts(seed, depth):
    base = gen_f2(seed, depth)
    p = base["prompt"]
    intro, table_text = p.split("\n\n")[:2]
    table = {}
    for line in table_text.split("\n"):
        s, rel, o = line.split(" | ")
        table[(s, rel)] = o
    start = re.search(r"^Start from (.+) and follow these relations in order:$", p, re.M).group(1)
    rels = re.findall(r"^\d+\. (.+)$", p, re.M)
    chain = [start]
    for rel in rels:
        chain.append(table[(chain[-1], rel)])
    if chain[-1] != base["answer"] or len(rels) != depth:
        raise RuntimeError("F2c: chain does not match F2")
    return base, intro, table_text, rels, chain


def _f2c_gen(variant):
    task = "F2c." + variant

    def gen(seed, depth):
        _check(task, seed, depth)
        base, intro, table_text, rels, chain = _f2c_parts(seed, depth)
        traps = dict(base["meta"]["traps"])
        if variant == "chain":
            body = base["prompt"][:-len(SUFFIX)]
            answer, atype = chain[-1], "str"
        elif variant == "last":
            body = ("%s\n\n%s\n\nStart from %s and follow these relations in order:\n1. %s\n\n"
                    "Find the row whose subject is the current entity and whose relation is the given one; its object is "
                    "the entity you reach. Which entity do you reach? Give its exact name."
                    % (intro, table_text, chain[-2], rels[-1]))
            answer, atype = chain[-1], "str"
        else:
            body = ("%s\n\n%s\n\nAnswer each lookup below independently: for each line \"subject | relation\", find "
                    "the row with that subject and relation and give its object.\n%s\n\n"
                    "Give the %d objects in this order as a comma-separated list in square brackets (exact names)."
                    % (intro, table_text, "\n".join("%d. %s | %s" % (i + 1, chain[i], rel) for i, rel in enumerate(rels)),
                       depth))
            answer, atype = chain[1:], "list_str"
            traps = {"last_" + k: chain[1:-1] + [v] for k, v in traps.items()}
            traps["shifted"] = chain[:-1]
        return _item(task, seed, depth, body, answer, atype, traps, variant=variant, n_rows=base["meta"]["n_rows"])

    return gen


def _solve_f2c_indep(prompt):
    table = {}
    for line in prompt.split("\n\n")[1].split("\n"):
        s, rel, o = line.split(" | ")
        table[(s, rel)] = o
    qs = re.findall(r"^\d+\. (.+) \| (.+)$", prompt.split("\n\n")[2], re.M)
    return [table[(s, rel)] for s, rel in qs]


for _v in ("chain", "last", "indep"):
    GENERATORS["F2c." + _v] = _f2c_gen(_v)
    DEPTH_RANGE["F2c." + _v] = (2, 6)
    DEFAULT_DEPTHS["F2c." + _v] = [2, 3, 4]
FAMILY_TASKS["F2c"] = ["F2c.chain", "F2c.last", "F2c.indep"]


# ---------------------------------------------------------------------------------------------------------------
# answer extraction and grading

_THINK_CLOSE = re.compile(r"</think\s*>", re.I)
_THINK_OPEN = re.compile(r"<think\s*>", re.I)
_ANSWER_KEY = re.compile(r"\b(?:final\s+)?answer\b[\s*_`]*[:" + _FULLWIDTH_COLON + "]", re.I)
_BOXED = re.compile(r"\\boxed\{(.*)\}")
_INT = re.compile(r"[+-]?\d+")
_LABEL = re.compile(r"^(?:box\s+)?[A-Za-z_]\w*\s*[:=]\s*", re.I)
_ARTICLE = re.compile(r"^(?:the|a|an)\s+", re.I)
_QUOTES = "'\"`"


def strip_think(text):
    """Keep what follows the last </think> (also when the opening tag was in the prompt); drop an unterminated
    <think> and everything after it."""
    last = None
    for last in _THINK_CLOSE.finditer(text):
        pass
    if last is not None:
        text = text[last.end():]
    m = _THINK_OPEN.search(text)
    return text[:m.start()] if m else text


def _clean(v):
    prev = None
    while v != prev:
        prev = v
        v = v.strip()
        m = _BOXED.fullmatch(v)
        if m:
            v = m.group(1)
        for w in ("**", "__", "`", "$"):
            if len(v) >= 2 * len(w) and v.startswith(w) and v.endswith(w):
                v = v[len(w):-len(w)]
        v = v.strip("*` \t")
        if len(v) > 1 and v[-1] in "." + _IDEOGRAPHIC_STOP:
            v = v[:-1]
    return v


def extract_answer(text):
    """The value of the last ANSWER: line after think stripping, or None. An empty value takes the next non-empty
    line."""
    body = strip_think(text or "")
    last = None
    for last in _ANSWER_KEY.finditer(body):
        pass
    if last is None:
        return None
    line, _, rest = body[last.end():].partition("\n")
    v = _clean(line)
    if not v:
        v = _clean(next((x for x in rest.split("\n") if x.strip()), ""))
    return v or None


def _norm_str(s):
    s = s.strip()
    while len(s) >= 2 and s[0] == s[-1] and s[0] in _QUOTES:
        s = s[1:-1].strip()
    return " ".join(s.split()).casefold().rstrip(".!")


def _norm_item(p):
    return _norm_str(_ARTICLE.sub("", _LABEL.sub("", _norm_str(p))))


def _parse_int(s):
    s = s.strip().replace(_MINUS_SIGN, "-").replace(" ", "")
    if not _INT.fullmatch(s):
        raise ValueError(s)
    return int(s)


def _split_list(v):
    s = v.strip()
    if s[:1] in ("[", "("):
        if not s.endswith("]" if s[0] == "[" else ")"):
            raise ValueError(v)
        s = s[1:-1]
    parts = [p.strip() for p in s.split(",")]
    if parts and parts[-1] == "":
        parts.pop()
    if any(p == "" for p in parts):
        raise ValueError(v)
    return parts


def parse_value(v, atype):
    """Normalise an extracted answer string for comparison; ValueError if it is malformed for the type."""
    if atype == "int":
        return _parse_int(v)
    if atype == "list_int":
        return [_parse_int(_LABEL.sub("", p)) for p in _split_list(v)]
    if atype == "list_str":
        return [_norm_item(p) for p in _split_list(v)]
    if atype == "str":
        return _norm_str(v)
    if atype == "pystr":  # case-sensitive; quotes optional
        s = v.strip()
        if len(s) >= 2 and s[0] == s[-1] and s[0] in "'\"":
            try:
                val = ast.literal_eval(s)
            except (ValueError, SyntaxError):
                raise ValueError(v)
            if not isinstance(val, str):
                raise ValueError(v)
            return val
        return s
    raise ValueError("unknown atype %r" % atype)


def norm_ref(answer, atype):
    """The reference answer (as stored in the item) in parse_value's normal form."""
    if atype == "int":
        return int(answer)
    if atype == "list_int":
        return [int(x) for x in answer]
    if atype == "list_str":
        return [_norm_item(x) for x in answer]
    if atype == "str":
        return _norm_str(answer)
    if atype == "pystr":
        return answer
    raise ValueError("unknown atype %r" % atype)


def format_answer(answer, atype):
    """The canonical text of a value after "ANSWER: "."""
    if atype in ("int", "str"):
        return str(answer)
    if atype == "list_int":
        return "[%s]" % ", ".join(str(x) for x in answer)
    if atype == "list_str":
        return "[%s]" % ", ".join(answer)
    if atype == "pystr":
        return repr(answer)
    raise ValueError("unknown atype %r" % atype)


def grade(item, response_text):
    """'pass' | 'fail' | 'unknown' (no ANSWER value after think stripping; count it as not passed)."""
    v = extract_answer(response_text)
    if v is None:
        return "unknown"
    atype = item["meta"]["atype"]
    try:
        got = parse_value(v, atype)
    except ValueError:
        return "fail"
    return "pass" if got == norm_ref(item["answer"], atype) else "fail"


# ---------------------------------------------------------------------------------------------------------------
# sets: build, files, hashes


def tasks_of(family):
    names = family.split(",") if isinstance(family, str) else list(family)
    out = []
    for f in (x.strip() for x in names):
        if f in FAMILY_TASKS:
            out += [t for t in FAMILY_TASKS[f] if t not in out]
        elif f in GENERATORS:
            if f not in out:
                out.append(f)
        else:
            raise ValueError("unknown family %r (known: %s)" % (f, ", ".join(list(FAMILY_TASKS) + list(GENERATORS))))
    return out


def build(family, depths=None, seeds=()):
    """Items for every task of family x depth x seed, in that order. depths=None uses DEFAULT_DEPTHS; a task with a
    single valid depth (NEG) always uses it."""
    items = []
    for task in tasks_of(family):
        lo, hi = DEPTH_RANGE[task]
        ds = [lo] if lo == hi else (DEFAULT_DEPTHS[task] if depths is None else list(depths))
        for d in ds:
            for s in seeds:
                items.append(GENERATORS[task](s, d))
    return items


def items_hash(items):
    """sha256 over the canonical JSON list of prompts, in item order."""
    blob = json.dumps([it["prompt"] for it in items], ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def items_full_hash(items):
    """sha256 over the canonical JSON of the whole items (answers and meta included)."""
    blob = json.dumps(items, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def write_jsonl(path, items):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        for it in items:
            f.write(json.dumps(it, ensure_ascii=False) + "\n")
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def read_jsonl(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def parse_ints(spec):
    """'0-19,25,100000-100004' -> ints in order, duplicates dropped."""
    out, seen = [], set()
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a, b = (int(x) for x in part.split("-", 1))
            if b < a:
                raise ValueError("empty range %r" % part)
            vals = range(a, b + 1)
        else:
            vals = [int(part)]
        for x in vals:
            if x not in seen:
                seen.add(x)
                out.append(x)
    return out


def check_seed_policy(seeds, allow_heldout):
    dev = [s for s in seeds if 0 <= s <= DEV_SEED_MAX]
    held = [s for s in seeds if s >= HELDOUT_SEED_MIN]
    bad = [s for s in seeds if s not in dev and s not in held]
    if bad:
        raise ValueError("seeds %s are outside dev 0..%d and held-out %d+" % (bad[:5], DEV_SEED_MAX, HELDOUT_SEED_MIN))
    if held and not allow_heldout:
        raise ValueError("held-out seeds (>= %d) need --allow-heldout" % HELDOUT_SEED_MIN)
    if held and dev:
        raise ValueError("do not mix dev and held-out seeds in one set")


# ---------------------------------------------------------------------------------------------------------------
# selftest


def _solve_perm(prompt):
    head = prompt.split("\n\n")[0]
    init = re.findall(r"box ([A-H]) holds the ([a-z]+)", head)
    st = dict(init)
    for line in prompt.split("\n"):
        m = re.match(r"\d+\. (.*)$", line)
        if not m:
            continue
        sw = re.fullmatch(r"Swap the contents of box ([A-H]) and box ([A-H])\.", m.group(1))
        moves = [(sw.group(1), sw.group(2)), (sw.group(2), sw.group(1))] if sw else \
            re.findall(r"box ([A-H]) into box ([A-H])", m.group(1))
        if len(moves) not in (2, 3):
            raise ValueError("unparsed operation %r" % line)
        new = dict(st)
        for a, b in moves:
            new[b] = st[a]
        st = new
    return [st[b] for b, _ in init]


def _solve_reg(prompt):
    m = re.search(r"Initially ([a-d] = -?\d+(?:, [a-d] = -?\d+)*)\.", prompt)
    regs = {k: int(v) for k, v in re.findall(r"([a-d]) = (-?\d+)", m.group(1))}
    order, skip = list(regs), False
    for op, args in re.findall(r"^\d+: (\w+) (.+)$", prompt, re.M):
        a = [x.strip() for x in args.split(",")]
        val = (lambda t: regs[t] if t in regs else int(t))
        if skip:
            skip = False
        elif op == "skipgt":
            skip = regs[a[0]] > regs[a[1]]
        elif op == "skipodd":
            skip = regs[a[0]] % 2 == 1
        elif op == "add":
            regs[a[0]] += val(a[1])
        elif op == "sub":
            regs[a[0]] -= val(a[1])
        elif op == "mov":
            regs[a[0]] = val(a[1])
        else:
            raise ValueError(op)
    return [regs[k] for k in order]


def _solve_f2(prompt):
    table, names = {}, set()
    for line in prompt.split("\n\n")[1].split("\n"):
        s, rel, o = line.split(" | ")
        if (s, rel) in table:
            raise ValueError("duplicate (subject, relation) %r" % ((s, rel),))
        table[(s, rel)] = o
        names.update((s, o))
    if len({_norm_str(n) for n in names}) != len(names):
        raise ValueError("names collide after normalisation")
    cur = re.search(r"^Start from (.+) and follow these relations in order:$", prompt, re.M).group(1)
    for rel in re.findall(r"^\d+\. (.+)$", prompt, re.M):
        cur = table[(cur, rel)]
    return cur


def _solve_f3(prompt):
    src = re.search(r"```python\n(.*?)```", prompt, re.S).group(1)
    arg = ast.literal_eval(re.search(r"`f\((.*)\)`", prompt).group(1))
    return run_f3(src, arg)[0]


def _solve_neg(prompt):
    q = prompt.split("\n")[0]
    m = re.match(r"What is (\d+) (\+|-|times) (\d+)\?", q)
    if m:
        a, op, b = int(m.group(1)), m.group(2), int(m.group(3))
        return a + b if op == "+" else a - b if op == "-" else a * b
    m = re.match(r"Which number is larger, (\d+) or (\d+)\?", q)
    if m:
        return max(int(m.group(1)), int(m.group(2)))
    m = re.match(r"Which letter of the English alphabet comes right after the letter '([a-y])'\?", q)
    if m:
        return chr(ord(m.group(1)) + 1)
    m = re.match(r"What is the first letter of the word '([a-z]+)'\?", q)
    if m:
        return m.group(1)[0]
    return None  # knowledge items: no independent solver


_SOLVERS = {"F1.perm": _solve_perm, "F1.reg": _solve_reg, "F2": _solve_f2, "F3": _solve_f3, "NEG": _solve_neg,
            "F2c.chain": _solve_f2, "F2c.last": _solve_f2, "F2c.indep": _solve_f2c_indep}
_SELFTEST_DEPTHS = {"F1.perm": (4, 8, 16, 32, 64, 128, 256), "F1.reg": (4, 8, 16, 32, 64, 128, 256),
                    "F2": (2, 3, 5, 7, 10, 18, 32), "F3": (1, 2, 3, 4, 6, 8, 12, 16, 24), "NEG": (1,),
                    "F2c.chain": (2, 3, 4, 6), "F2c.last": (2, 3, 4, 6), "F2c.indep": (2, 3, 4, 6)}
_SELFTEST_SEEDS = range(50)


def _perturb(ans, atype):
    if atype == "int":
        return [ans + 1, ans - 1, ans + 10]
    if atype == "list_int":
        return [[ans[0] + 1] + ans[1:], ans[:-1] + [ans[-1] - 1], ans[:-1], ans + [0], ans[::-1]]
    if atype == "list_str":
        swapped = [ans[1], ans[0]] + ans[2:]
        return [swapped, ans[1:] + ans[:1], ans[::-1], ans[:-1]]
    return [ans + "x", ans[:-1], "x" + ans, ans[::-1]]


def _wrong_values(item):
    at, ans = item["meta"]["atype"], item["answer"]
    ref, seen, out = norm_ref(ans, at), [], []
    for c in list(item["meta"]["traps"].values()) + _perturb(ans, at):
        n = norm_ref(c, at)
        if n == ref or n in seen or not format_answer(c, at).strip() or n in ("", []):
            continue
        seen.append(n)
        out.append(c)
    return out


def _battery(ref_text, wrong_text):
    """(response, expected grade) around a correctly formatted value and a wrong one."""
    return [
        ("ANSWER: %s" % ref_text, "pass"),
        ("Tracing step by step.\nDone.\n\nANSWER: %s\n" % ref_text, "pass"),
        ("**ANSWER:** %s" % ref_text, "pass"),
        ("**ANSWER: %s**" % ref_text, "pass"),
        ("answer: `%s`." % ref_text, "pass"),
        ("Final Answer: %s" % ref_text, "pass"),
        ("ANSWER :\n%s" % ref_text, "pass"),
        ("ANSWER: %s\nWait, let me re-check.\nANSWER: %s" % (wrong_text, ref_text), "pass"),
        ("<think>\nFirst guess ANSWER: %s\n</think>\n\nANSWER: %s" % (wrong_text, ref_text), "pass"),
        ("Reasoning whose <think> tag was in the prompt.\nANSWER: %s\n</think>\nANSWER: %s" % (wrong_text, ref_text),
         "pass"),
        ("<think>\nANSWER: %s\n</think>\nANSWER: %s" % (ref_text, wrong_text), "fail"),
        ("<think>\nStill thinking... ANSWER: %s" % ref_text, "unknown"),
        ("<think>\nok\n</think>\nThe result is %s." % ref_text, "unknown"),
        ("The result is %s." % ref_text, "unknown"),
        ("ANSWER:", "unknown"),
        ("", "unknown"),
    ]


def _canon(item):
    return json.dumps(item, ensure_ascii=False, sort_keys=True)


# The e1.0 ranges: GOLDEN_SHA256 pins items at these depths (unchanged by the Q0 widening); GOLDEN_WIDE_SHA256 pins the
# widened ones.
_GOLDEN_RANGE = {"F1.perm": (4, 64), "F1.reg": (4, 64), "F2": (2, 10), "F3": (1, 8), "NEG": (1, 1)}
GOLDEN_WIDE_SHA256 = '9b7d3f4683b16a10040794845c5bf68e3d81d20bb44c84961e75aebff666849f'
GOLDEN_F2C_SHA256 = '643a5d674cf8ee5f2402abf376b5a09787c7bdb99a537a062c12ae80a6f6384b'


def _golden_items(ranges=None):
    items = []
    ranges = ranges or _GOLDEN_RANGE
    for task in ranges:
        lo, hi = ranges[task]
        for d in sorted({lo, (lo + hi) // 2, hi}):
            for s in (0, 1, 2, DEV_SEED_MAX, HELDOUT_SEED_MIN):
                items.append(GENERATORS[task](s, d))
    return items


def selftest():
    t0 = time.time()
    n_items = n_grades = 0
    for task, depths in _SELFTEST_DEPTHS.items():
        for d in depths:
            prompts, chars, work, traps_n, wrong_n = set(), [], [], 0, 0
            for s in _SELFTEST_SEEDS:
                it = GENERATORS[task](s, d)
                tag = it["id"]
                assert _canon(it) == _canon(GENERATORS[task](s, d)), "%s: not deterministic" % tag
                assert json.loads(json.dumps(it)) == it, "%s: JSON round trip" % tag
                assert (it["family"], it["depth"], it["seed"]) == (task.split(".")[0], d, s), tag
                assert it["prompt"].endswith(SUFFIX), tag
                at = it["meta"]["atype"]
                ref = norm_ref(it["answer"], at)
                solved = _SOLVERS[task](it["prompt"])
                if solved is not None:
                    assert norm_ref(solved, at) == ref, "%s: prompt re-solve %r != %r" % (tag, solved, it["answer"])
                ref_text = format_answer(it["answer"], at)
                assert parse_value(ref_text, at) == ref, "%s: format/parse round trip" % tag
                assert it["meta"]["traps"], "%s: no trap answers" % tag
                wrongs = _wrong_values(it)
                assert len(wrongs) >= 3, "%s: only %d wrong answers" % (tag, len(wrongs))
                for w in wrongs:
                    wt = format_answer(w, at)
                    for resp in ("ANSWER: %s" % wt, "<think>\nANSWER: %s\n</think>\nANSWER: %s" % (ref_text, wt)):
                        g = grade(it, resp)
                        assert g == "fail", "%s: wrong %r graded %s" % (tag, wt, g)
                        n_grades += 1
                for resp, want in _battery(ref_text, format_answer(wrongs[0], at)):
                    g = grade(it, resp)
                    assert g == want, "%s: %r graded %s, want %s" % (tag, resp[-120:], g, want)
                    n_grades += 1
                prompts.add(it["prompt"])
                chars.append(len(it["prompt"]))
                m = it["meta"]
                work.append({"F1.perm": d, "F1.reg": d - m.get("n_skipped", 0), "F2": m.get("n_rows", 0),
                             "F3": m.get("exec_steps", 0), "NEG": 0}.get(task, m.get("n_rows", 0)))
                traps_n += len(m["traps"])
                wrong_n += len(wrongs)
                n_items += 1
            n = len(_SELFTEST_SEEDS)
            if task != "NEG":
                assert len(prompts) == n, "%s d=%d: %d duplicate prompts" % (task, d, n - len(prompts))
            print("%-8s d=%-3d n=%d unique=%d prompt_chars mean %5d max %5d  work mean %6.1f  traps/item %.1f  "
                  "wrong/item %.1f" % (task, d, n, len(prompts), sum(chars) / n, max(chars), sum(work) / n,
                                       traps_n / n, wrong_n / n))
    print("  work = F1.perm ops, F1.reg executed instructions, F2 table rows, F3 executed statements")
    digest = items_full_hash(_golden_items())
    proc = subprocess.run([sys.executable, "-I", "-B", os.path.abspath(__file__), "_digest"], capture_output=True,
                          text=True, timeout=120)
    assert proc.returncode == 0 and proc.stdout.strip() == digest, "cross-process digest differs: %r" % proc.stdout
    print("cross-process determinism: ok (%s)" % digest)
    if GOLDEN_SHA256 is None:
        print("golden: not pinned yet (set GOLDEN_SHA256 = %r)" % digest)
    else:
        assert digest == GOLDEN_SHA256, "golden digest changed: %s != %s" % (digest, GOLDEN_SHA256)
        print("golden: ok")
    wide = items_full_hash(_golden_items({t: DEPTH_RANGE[t] for t in _GOLDEN_RANGE}))
    f2c = items_full_hash(_golden_items({t: DEPTH_RANGE[t] for t in FAMILY_TASKS["F2c"]}))
    if GOLDEN_F2C_SHA256 is None:
        print("golden F2c: not pinned yet (set GOLDEN_F2C_SHA256 = %r)" % f2c)
    else:
        assert f2c == GOLDEN_F2C_SHA256, "golden F2c digest changed: %s != %s" % (f2c, GOLDEN_F2C_SHA256)
        print("golden F2c: ok")
    if GOLDEN_WIDE_SHA256 is None:
        print("golden wide: not pinned yet (set GOLDEN_WIDE_SHA256 = %r)" % wide)
    else:
        assert wide == GOLDEN_WIDE_SHA256, "golden wide digest changed: %s != %s" % (wide, GOLDEN_WIDE_SHA256)
        print("golden wide: ok")
    print("selftest OK: %d items, %d gradings, %.1f s" % (n_items, n_grades, time.time() - t0))


# ---------------------------------------------------------------------------------------------------------------
# CLI


def _opts(argv, flags=("--allow-heldout",)):
    opts, pos, i = {}, [], 0
    while i < len(argv):
        a = argv[i]
        if a in flags:
            opts[a], i = True, i + 1
        elif a.startswith("--"):
            if i + 1 >= len(argv):
                sys.exit("missing value for %s" % a)
            opts[a], i = argv[i + 1], i + 2
        else:
            pos.append(a)
            i += 1
    return opts, pos


def cmd_build(argv):
    o, _ = _opts(argv)
    for k in ("--family", "--seeds", "--out"):
        if k not in o:
            sys.exit("build needs %s\n%s" % (k, __doc__))
    try:
        seeds = parse_ints(o["--seeds"])
        check_seed_policy(seeds, bool(o.get("--allow-heldout")))
        items = build(o["--family"], parse_ints(o["--depths"]) if "--depths" in o else None, seeds)
    except ValueError as e:
        sys.exit("build: %s" % e)
    write_jsonl(o["--out"], items)
    print("wrote %d items to %s" % (len(items), o["--out"]))
    print("prompts sha256 %s" % items_hash(items))
    print("items sha256   %s" % items_full_hash(items))


def cmd_hash(argv):
    if len(argv) != 1:
        sys.exit(__doc__)
    items = read_jsonl(argv[0])
    print("%s: %d items" % (argv[0], len(items)))
    print("prompts sha256 %s" % items_hash(items))
    print("items sha256   %s" % items_full_hash(items))


def main(argv):
    if not argv or argv[0] not in ("build", "hash", "selftest", "_digest"):
        sys.exit(__doc__)
    if argv[0] == "build":
        cmd_build(argv[1:])
    elif argv[0] == "hash":
        cmd_hash(argv[1:])
    elif argv[0] == "selftest":
        selftest()
    else:
        print(items_full_hash(_golden_items()))


if __name__ == "__main__":
    main(sys.argv[1:])

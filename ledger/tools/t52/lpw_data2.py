#!/usr/bin/env python3
"""T52 LPW00 data contract, LPW03 pool: train / dev / screen problems (stdlib only, fixed seeds).
usage: lpw_data2.py build OUT.json | selftest | mutants [N] | javacheck N | stats
Splits do not share problem templates (code: pipeline signature; math / struct / retrieval: template id).
Every key is produced by one reference and checked against independent re-derivations (selftest); the Java and
Python code problems share one semantics: list pipelines built from a fixed table of operations.
Scores are 0 / 1; the scorer is the same for all splits. Nothing here uses a model.
"""
import hashlib
import itertools
import json
import math
import os
import random
import re
import sys

SEED = 20261202
QUOTA = {  # family -> (train, dev, screen)
    "code": (384, 48, 96), "math": (256, 32, 64), "struct": (256, 32, 64), "retr": (128, 16, 32)}
SPLITS = ("train", "dev", "screen")


def rng(*key):
    return random.Random("%d:%s" % (SEED, ":".join(map(str, key))))


# ---- code: pipelines of list operations ---------------------------------------------------------------------------
# id, sampler, English text, python source (list x -> x), independent interpreter, Java source (int[] x -> x)

LIST_OPS = {
    "rev": (lambda r: (), lambda p: "reverse the list", lambda p: "x = x[::-1]",
            lambda p, a: [a[i] for i in range(len(a) - 1, -1, -1)], lambda p: "x = H.rev(x);"),
    "sorta": (lambda r: (), lambda p: "sort the list in ascending order", lambda p: "x = sorted(x)",
              lambda p, a: list(a) if len(a) < 2 else sorted(a, key=lambda v: v), lambda p: "x = H.sort(x, true);"),
    "sortd": (lambda r: (), lambda p: "sort the list in descending order", lambda p: "x = sorted(x, reverse=True)",
              lambda p, a: list(reversed(sorted(a))), lambda p: "x = H.sort(x, false);"),
    "dedup": (lambda r: (), lambda p: "keep only the first occurrence of every value, in the original order",
              lambda p: "x = list(dict.fromkeys(x))",
              lambda p, a: [v for i, v in enumerate(a) if v not in a[:i]], lambda p: "x = H.dedup(x);"),
    "add": (lambda r: (r.randint(1, 9),), lambda p: "add %d to every element" % p[0], lambda p: "x = [v + %d for v in x]" % p[0],
            lambda p, a: list(map(lambda v: v + p[0], a)), lambda p: "x = H.add(x, %d);" % p[0]),
    "sub": (lambda r: (r.randint(1, 9),), lambda p: "subtract %d from every element" % p[0], lambda p: "x = [v - %d for v in x]" % p[0],
            lambda p, a: [v + (-p[0]) for v in a], lambda p: "x = H.add(x, -%d);" % p[0]),
    "mul": (lambda r: (r.randint(2, 5),), lambda p: "multiply every element by %d" % p[0], lambda p: "x = [v * %d for v in x]" % p[0],
            lambda p, a: [sum([v] * p[0]) if v >= 0 else -sum([-v] * p[0]) for v in a], lambda p: "x = H.mul(x, %d);" % p[0]),
    "absv": (lambda r: (), lambda p: "replace every element by its absolute value", lambda p: "x = [abs(v) for v in x]",
             lambda p, a: [v if v >= 0 else -v for v in a], lambda p: "x = H.absv(x);"),
    "neg": (lambda r: (), lambda p: "negate every element", lambda p: "x = [-v for v in x]",
            lambda p, a: [0 - v for v in a], lambda p: "x = H.neg(x);"),
    "mod": (lambda r: (r.randint(3, 9),), lambda p: "replace every element by its remainder modulo %d (the remainder is always in 0..%d, also for negative numbers)" % (p[0], p[0] - 1),
            lambda p: "x = [v %% %d for v in x]" % p[0], lambda p, a: [((v % p[0]) + p[0]) % p[0] for v in a], lambda p: "x = H.mod(x, %d);" % p[0]),
    "even": (lambda r: (), lambda p: "keep only the even elements", lambda p: "x = [v for v in x if v % 2 == 0]",
             lambda p, a: [v for v in a if not (v & 1)], lambda p: "x = H.even(x);"),
    "gt": (lambda r: (r.randint(-5, 5),), lambda p: "keep only the elements greater than %d" % p[0], lambda p: "x = [v for v in x if v > %d]" % p[0],
           lambda p, a: list(filter(lambda v: not (v <= p[0]), a)), lambda p: "x = H.gt(x, %d);" % p[0]),
    "divby": (lambda r: (r.randint(2, 5),), lambda p: "keep only the elements divisible by %d" % p[0], lambda p: "x = [v for v in x if v %% %d == 0]" % p[0],
              lambda p, a: [v for v in a if v - p[0] * (v // p[0]) == 0], lambda p: "x = H.divby(x, %d);" % p[0]),
    "take": (lambda r: (r.randint(1, 5),), lambda p: "keep only the first %d elements (all of them if there are fewer)" % p[0], lambda p: "x = x[:%d]" % p[0],
             lambda p, a: [a[i] for i in range(min(p[0], len(a)))], lambda p: "x = H.take(x, %d);" % p[0]),
    "drop": (lambda r: (r.randint(1, 4),), lambda p: "remove the first %d elements (the result is empty if there are not more)" % p[0], lambda p: "x = x[%d:]" % p[0],
             lambda p, a: [a[i] for i in range(p[0], len(a))], lambda p: "x = H.drop(x, %d);" % p[0]),
    "rotl": (lambda r: (r.randint(1, 4),), lambda p: "rotate the list to the left by %d positions (element i moves to position i - %d, wrapping around; an empty list stays empty)" % (p[0], p[0]),
             lambda p: "x = (x[%d %% len(x):] + x[:%d %% len(x)]) if x else x" % (p[0], p[0]),
             lambda p, a: [a[(i + p[0]) % len(a)] for i in range(len(a))] if a else [], lambda p: "x = H.rotl(x, %d);" % p[0]),
    "clip": (lambda r: (lambda lo: (lo, lo + r.randint(3, 10)))(r.randint(-8, 4)), lambda p: "replace every element smaller than %d by %d and every element greater than %d by %d" % (p[0], p[0], p[1], p[1]),
             lambda p: "x = [max(%d, min(%d, v)) for v in x]" % (p[0], p[1]), lambda p, a: [p[0] if v < p[0] else (p[1] if v > p[1] else v) for v in a], lambda p: "x = H.clip(x, %d, %d);" % p),
    "psum": (lambda r: (), lambda p: "replace the list by its running sums (position i holds the sum of the elements 0..i)",
             lambda p: "x = [sum(x[:i + 1]) for i in range(len(x))]", lambda p, a: [sum(a[:i + 1]) for i in range(len(a))], lambda p: "x = H.psum(x);"),
    "diff": (lambda r: (), lambda p: "replace the list by the differences x[i+1] - x[i] of neighbours (a list with fewer than two elements becomes empty)",
             lambda p: "x = [b - a for a, b in zip(x, x[1:])]", lambda p, a: [a[i + 1] - a[i] for i in range(len(a) - 1)] if len(a) > 1 else [], lambda p: "x = H.diff(x);"),
}

AGGS = {
    "sum": ("the sum of the elements (0 for an empty list)", "return sum(x)", lambda a: __import__("functools").reduce(lambda s, v: s + v, a, 0), "return H.sum(x);", "int"),
    "maxz": ("the largest element (0 for an empty list)", "return max(x) if x else 0", lambda a: sorted(a)[-1] if a else 0, "return H.maxz(x);", "int"),
    "minz": ("the smallest element (0 for an empty list)", "return min(x) if x else 0", lambda a: sorted(a)[0] if a else 0, "return H.minz(x);", "int"),
    "count": ("the number of elements", "return len(x)", lambda a: sum(1 for _ in a), "return x.length;", "int"),
    "sumsq": ("the sum of the squares of the elements", "return sum(v * v for v in x)", lambda a: sum(v ** 2 for v in a), "return H.sumsq(x);", "int"),
    "alt": ("the alternating sum x[0] - x[1] + x[2] - ... (0 for an empty list)", "return sum(v if i % 2 == 0 else -v for i, v in enumerate(x))",
            lambda a: sum(a[0::2]) - sum(a[1::2]), "return H.alt(x);", "int"),
    "xorall": ("the bitwise XOR of all elements (0 for an empty list)", "r = 0\nfor v in x:\n    r ^= v\nreturn r",
               lambda a: __import__("functools").reduce(lambda s, v: s ^ v, a, 0), "return H.xorall(x);", "int"),
    "distinct": ("the number of distinct values", "return len(set(x))", lambda a: len([v for i, v in enumerate(a) if v not in a[:i]]), "return H.distinct(x);", "int"),
    "longest": ("the length of the longest run of equal neighbouring elements (0 for an empty list)",
                "best, run = 0, 0\nfor i, v in enumerate(x):\n    run = run + 1 if i and v == x[i - 1] else 1\n    best = max(best, run)\nreturn best",
                lambda a: max([len(list(g)) for _, g in itertools.groupby(a)] or [0]), "return H.longest(x);", "int"),
    "list": ("the resulting list", "return x", None, "return x;", "int[]"),
}

JAVA_HELPER = r'''class H {
  static int[] copy(int[] a){return a.clone();}
  static int[] rev(int[] a){int[] b=new int[a.length];for(int i=0;i<a.length;i++)b[i]=a[a.length-1-i];return b;}
  static int[] sort(int[] a, boolean asc){int[] b=a.clone();java.util.Arrays.sort(b);if(!asc)b=rev(b);return b;}
  static int[] dedup(int[] a){java.util.LinkedHashSet<Integer> s=new java.util.LinkedHashSet<>();for(int v:a)s.add(v);int[] b=new int[s.size()];int i=0;for(int v:s)b[i++]=v;return b;}
  static int[] add(int[] a,int k){int[] b=a.clone();for(int i=0;i<b.length;i++)b[i]+=k;return b;}
  static int[] mul(int[] a,int k){int[] b=a.clone();for(int i=0;i<b.length;i++)b[i]*=k;return b;}
  static int[] absv(int[] a){int[] b=a.clone();for(int i=0;i<b.length;i++)b[i]=Math.abs(b[i]);return b;}
  static int[] neg(int[] a){int[] b=a.clone();for(int i=0;i<b.length;i++)b[i]=-b[i];return b;}
  static int[] mod(int[] a,int m){int[] b=a.clone();for(int i=0;i<b.length;i++)b[i]=Math.floorMod(b[i],m);return b;}
  static int[] filt(int[] a,java.util.function.IntPredicate p){return java.util.Arrays.stream(a).filter(p).toArray();}
  static int[] even(int[] a){return filt(a,v->v%2==0);}
  static int[] gt(int[] a,int k){return filt(a,v->v>k);}
  static int[] divby(int[] a,int k){return filt(a,v->v%k==0);}
  static int[] take(int[] a,int k){return java.util.Arrays.copyOf(a,Math.min(k,a.length));}
  static int[] drop(int[] a,int k){return k>=a.length?new int[0]:java.util.Arrays.copyOfRange(a,k,a.length);}
  static int[] rotl(int[] a,int k){int[] b=new int[a.length];for(int i=0;i<a.length;i++)b[i]=a[(i+k)%a.length];return b;}
  static int[] clip(int[] a,int lo,int hi){int[] b=a.clone();for(int i=0;i<b.length;i++)b[i]=Math.max(lo,Math.min(hi,b[i]));return b;}
  static int[] psum(int[] a){int[] b=new int[a.length];int s=0;for(int i=0;i<a.length;i++){s+=a[i];b[i]=s;}return b;}
  static int[] diff(int[] a){if(a.length<2)return new int[0];int[] b=new int[a.length-1];for(int i=0;i+1<a.length;i++)b[i]=a[i+1]-a[i];return b;}
  static int sum(int[] a){int s=0;for(int v:a)s+=v;return s;}
  static int maxz(int[] a){if(a.length==0)return 0;int m=a[0];for(int v:a)m=Math.max(m,v);return m;}
  static int minz(int[] a){if(a.length==0)return 0;int m=a[0];for(int v:a)m=Math.min(m,v);return m;}
  static int sumsq(int[] a){int s=0;for(int v:a)s+=v*v;return s;}
  static int alt(int[] a){int s=0;for(int i=0;i<a.length;i++)s+=(i%2==0)?a[i]:-a[i];return s;}
  static int xorall(int[] a){int s=0;for(int v:a)s^=v;return s;}
  static int distinct(int[] a){java.util.HashSet<Integer> s=new java.util.HashSet<>();for(int v:a)s.add(v);return s.size();}
  static int longest(int[] a){int b=0,r=0;for(int i=0;i<a.length;i++){r=(i>0&&a[i]==a[i-1])?r+1:1;b=Math.max(b,r);}return b;}
}
'''


def pipeline(r):
    ops = []
    n = r.randint(2, 4)
    names = list(LIST_OPS)
    muls = 0
    while len(ops) < n:
        o = r.choice(names)
        if o == "mul":
            muls += 1
            if muls > 1:
                continue
        if ops and ops[-1][0] == o:
            continue
        ops.append((o, LIST_OPS[o][0](r)))
    agg = r.choice(list(AGGS)) if r.random() < 0.8 else "list"
    return ops, agg


def signature(ops, agg):
    return "-".join(o for o, _ in ops) + "|" + agg


def py_src(ops, agg):
    out = ["def solve(a):", "    x = list(a)"]
    for o, p in ops:
        out += ["    " + l for l in LIST_OPS[o][2](p).split("\n")]
    out += ["    " + l for l in AGGS[agg][1].split("\n")]
    return "\n".join(out) + "\n"


def interp(ops, agg, a):
    """Second, independent implementation: an interpreter over the same description (no shared code with py_src)."""
    x = list(a)
    for o, p in ops:
        x = LIST_OPS[o][3](p, x)
    if agg == "list":
        return x
    return AGGS[agg][2](x)


def java_src(ops, agg):
    """Reference Java (only used to validate the harness and the semantics)."""
    body = ["int[] x = a.clone();"] + [LIST_OPS[o][4](p) for o, p in ops]
    ret = AGGS[agg][4]
    return "class Solution { static %s solve(int[] a) { %s } }\n" % (ret, " ".join(body + [AGGS[agg][3]]))


def statement(ops, agg, lang):
    steps = "; ".join("%d) %s" % (i + 1, LIST_OPS[o][1](p)) for i, (o, p) in enumerate(ops))
    ret = AGGS[agg][0]
    if lang == "java":
        sig = "class Solution { static %s solve(int[] a) { ... } }" % AGGS[agg][4]
        return ("Write Java code: %s. The input is an array a of integers (length 0 to 8, values between -20 and 20). "
                "Apply these steps in order to a copy of the array: %s. Then return %s. "
                "Reply with one Java code block containing a class named Solution with the static method solve (no main method, "
                "no input or output, standard library only)." % (sig, steps, ret))
    return ("Write a Python function solve(a). The input is a list a of integers (length 0 to 8, values between -20 and 20). "
            "Apply these steps in order to a copy of the list: %s. Then return %s. "
            "Reply with one Python code block defining solve (no input or output, standard library only)." % (steps, ret))


def code_tests(ops, agg, r, n=14):
    tests, seen = [], set()
    for t in range(200):
        if len(tests) >= n:
            break
        a = [] if t == 0 else [r.randint(-20, 20) for _ in range(1 if t == 1 else r.randint(1, 8))]
        k = tuple(a)
        if k in seen:
            continue
        seen.add(k)
        tests.append({"args": a, "want": interp(ops, agg, a)})
    return tests


def code_problem(seed_r, lang, want_sig=None):
    """Random pipeline whose answers are not constant over the tests (rejects degenerate pipelines)."""
    while True:
        ops, agg = pipeline(seed_r)
        tests = code_tests(ops, agg, seed_r)
        outs = [json.dumps(t["want"]) for t in tests]
        if len(set(outs)) < 4:
            continue
        # every step must matter: dropping any one of them changes the answer on at least two tests
        if any(sum(interp(ops[:i] + ops[i + 1:], agg, t["args"]) != t["want"] for t in tests) < 2 for i in range(len(ops))):
            continue
        ex = next(t for t in tests if len(t["args"]) >= 3)
        text = statement(ops, agg, lang) + " Example: solve(%s) returns %s." % (ex["args"], ex["want"])
        sig = signature(ops, agg)
        return sig, text, {"lang": lang, "ops": [[o, list(p)] for o, p in ops], "agg": agg, "src": py_src(ops, agg), "tests": tests}


def build_code():
    out = {s: [] for s in SPLITS}
    need = {s: QUOTA["code"][i] for i, s in enumerate(SPLITS)}
    used = {}
    k = 0
    # deterministic split of the signature space: the same signature never appears in two splits
    while any(len(out[s]) < need[s] for s in SPLITS):
        r = rng("code", k); k += 1
        lang = "java" if r.random() < 2 / 3 else "python"
        sig, text, spec = code_problem(r, lang)
        h = int(hashlib.sha256((str(SEED) + sig).encode()).hexdigest(), 16) % 10
        s = "train" if h < 7 else ("dev" if h < 8 else "screen")
        if len(out[s]) >= need[s] or used.get((s, sig), 0) >= 4:
            continue
        used[(s, sig)] = used.get((s, sig), 0) + 1
        out[s].append({"family": "code", "sig": sig, "prompt": text, "answer": spec})
    return out


# ---- math ---------------------------------------------------------------------------------------------------------

def _gcd(a, b):
    while b:
        a, b = b, a % b
    return a


def M_system(r):
    while True:
        a, b, c, d = (r.randint(2, 9) for _ in range(4))
        x, y = r.randint(-8, 8), r.randint(-8, 8)
        if a * d != b * c and (x, y) != (0, 0):
            break
    e, f = a * x + b * y, c * x + d * y
    p, q = r.randint(2, 7), r.randint(2, 7)
    sol = [(i, j) for i in range(-40, 41) for j in range(-40, 41) if a * i + b * j == e and c * i + d * j == f]
    return ("Find the integers x and y with %dx + %dy = %d and %dx + %dy = %d. Compute %dx + %dy." % (a, b, e, c, d, f, p, q), p * x + q * y,
            lambda: p * sol[0][0] + q * sol[0][1] if len(sol) == 1 else None)


def M_recur(r):
    p, q, m, a0, n = r.randint(3, 9), r.randint(2, 20), r.randint(30, 150), r.randint(1, 20), r.randint(5, 12)

    def it():
        v = a0
        for _ in range(n):
            v = (v * p + q) % m
        return v

    # closed check: recursion with an explicit stack of terms (independent of the generator loop)
    def chk():
        terms = [a0]
        while len(terms) <= n:
            terms.append((terms[-1] * p + q) - ((terms[-1] * p + q) // m) * m)
        return terms[n]
    return ("A sequence is defined by a0 = %d and a(k+1) = (%d*a(k) + %d) mod %d. What is a(%d)?" % (a0, p, q, m, n), it(), chk)


def M_gcdlcm(r):
    a, b, c, d = (r.randint(20, 200) for _ in range(4))
    return ("Compute gcd(%d, %d) * %d + lcm(%d, %d)." % (a, b, c, c, d), math.gcd(a, b) * c + c * d // math.gcd(c, d),
            lambda: _gcd(a, b) * c + next(k for k in range(max(c, d), c * d + 1) if k % c == 0 and k % d == 0))


def M_digits(r):
    n = r.randint(10 ** 5, 10 ** 8)
    s = sum(map(int, str(n)))
    return ("Let D be the sum of the decimal digits of %d. Compute D * D - %d." % (n, s % 7), s * s - s % 7,
            lambda: (lambda z: z * z - z % 7)(__import__("functools").reduce(lambda t, ch: t + (ord(ch) - 48), str(n), 0)))


def M_base(r):
    b = r.randint(3, 9)
    ds = [r.randint(1, b - 1)] + [r.randint(0, b - 1) for _ in range(5)]
    n = int("".join(map(str, ds)), b)
    return ("The number %s is written in base %d. What is its value in base 10?" % ("".join(map(str, ds)), b), n,
            lambda: sum(d * b ** (len(ds) - 1 - i) for i, d in enumerate(ds)))


def M_multiples(r):
    n, k = r.randint(50, 300), r.randint(3, 13)
    return ("What is the sum of all multiples of %d from 1 to %d (inclusive)?" % (k, n), sum(x for x in range(1, n + 1) if x % k == 0),
            lambda: k * (n // k) * (n // k + 1) // 2)


def M_seq(r):
    a, b, c, n = r.randint(1, 4), r.randint(-5, 5), r.randint(-9, 9), r.randint(4, 15)
    tot = sum(a * i * i + b * i + c for i in range(1, n + 1))
    return ("Let f(i) = %di^2 + %di + %d. Compute f(1) + f(2) + ... + f(%d)." % (a, b, c, n), tot,
            lambda: a * n * (n + 1) * (2 * n + 1) // 6 + b * n * (n + 1) // 2 + c * n)


def M_modpow(r):
    a, b, m, k = r.randint(2, 30), r.randint(5, 40), r.randint(7, 97), r.randint(2, 20)
    return ("Compute ((%d^%d) mod %d) * %d, and give the remainder of the result when divided by 1000." % (a, b, m, k), (pow(a, b, m) * k) % 1000,
            lambda: ((lambda e: e % m)(__import__("functools").reduce(lambda s, _: (s * a) % m, range(b), 1)) * k) % 1000)


def M_perm(r):
    n, k = r.randint(4, 7), r.randint(2, 3)
    return ("How many ordered arrangements of %d distinct items out of %d distinct items are there?" % (k, n), math.perm(n, k),
            lambda: sum(1 for _ in itertools.permutations(range(n), k)))


def M_div(r):
    a, b = r.sample([2, 3, 5, 7, 11], 2)
    n = r.randint(60, 300)
    return ("How many integers from 1 to %d are divisible by %d or by %d?" % (n, a, b), n // a + n // b - n // (a * b), lambda: sum(1 for x in range(1, n + 1) if x % a == 0 or x % b == 0))


def M_poly(r):
    c, x, m = [r.randint(-9, 9) for _ in range(5)], r.randint(-6, 6), r.randint(11, 60)
    val = sum(v * x ** i for i, v in enumerate(reversed(c)))
    return ("Evaluate %s at x = %d and give the value modulo %d (a number in 0..%d)." %
            (" + ".join("%d*x^%d" % (v, len(c) - 1 - i) for i, v in enumerate(c)), x, m, m - 1), val % m,
            lambda: (lambda acc: acc % m)(__import__("functools").reduce(lambda acc, v: acc * x + v, c, 0)))


def M_clock(r):
    h, mi, add = r.randint(0, 23), r.randint(0, 59), r.randint(100, 3000)
    tot = (h * 60 + mi + add) % 1440
    return ("A clock shows %02d:%02d. %d minutes later, how many minutes past midnight does it show (0 to 1439)?" % (h, mi, add), tot,
            lambda: (lambda t: t - 1440 * (t // 1440))(h * 60 + mi + add))


def M_det(r):
    a, b, c, d = (r.randint(-9, 9) for _ in range(4))
    return ("Compute the determinant of the 2x2 matrix [[%d, %d], [%d, %d]] and add 100." % (a, b, c, d), a * d - b * c + 100,
            lambda: sum([a * d, -b * c]) + 100)


MATH = {"train": [M_system, M_recur, M_gcdlcm, M_digits, M_base, M_multiples, M_seq, M_modpow], "dev": [M_perm, M_div], "screen": [M_poly, M_clock, M_det]}

# ---- struct -------------------------------------------------------------------------------------------------------

NAMES = ["赵晓明", "钱丽华", "孙建国", "李思远", "周雨桐", "吴海涛", "郑静怡", "王志强", "冯若曦", "陈浩然"]
CITY = ["杭州", "成都", "武汉", "西安", "苏州", "长沙"]


def S_order(r):
    n, oid, q, p, mo, d, c = r.choice(NAMES), r.randint(10 ** 5, 10 ** 6 - 1), r.randint(1, 20), r.randint(5, 300), r.randint(1, 12), r.randint(1, 28), r.choice(CITY)
    return "订单记录：客户%s于2026年%d月%d日在%s下单，订单号%d，购买商品%d件，单价%d元。" % (n, mo, d, c, oid, q, p), \
        "customer (string), order_id (integer), quantity (integer), total_yuan (integer, quantity times unit price), date (YYYY-MM-DD)", \
        {"customer": n, "order_id": oid, "quantity": q, "total_yuan": q * p, "date": "2026-%02d-%02d" % (mo, d)}


def S_meeting(r):
    a, b = r.sample(NAMES, 2)
    h, m, dur, room = r.randint(8, 17), r.choice([0, 15, 30, 45]), r.choice([30, 45, 60, 90]), r.randint(101, 599)
    e = h * 60 + m + dur
    return "会议通知：%s与%s将于%02d:%02d在%d会议室开会，预计%d分钟。" % (a, b, h, m, room, dur), \
        "attendees (list of names in the given order), start (HH:MM), end (HH:MM), room (integer)", {"attendees": [a, b], "start": "%02d:%02d" % (h, m), "end": "%02d:%02d" % (e // 60, e % 60), "room": room}


def S_rank(r):
    ns = r.sample(NAMES, 5)
    sc = r.sample(range(40, 100), 5)
    rk = [n for n, _ in sorted(zip(ns, sc), key=lambda t: -t[1])]
    return "；".join("%s得分%d" % t for t in zip(ns, sc)) + "。", "ranking (list of names, highest score first), top_score (integer), average (number, rounded to one decimal)", \
        {"ranking": rk, "top_score": max(sc), "average": round(sum(sc) / 5, 1)}


def S_stock(r):
    items = [(x, r.randint(1, 50), r.randint(1, 9)) for x in r.sample(["螺丝", "垫片", "轴承", "弹簧", "螺母", "齿轮", "皮带"], 5)]
    thr = r.choice([10, 20, 30])
    return "；".join("%s库存%d箱，单价%d元" % t for t in items) + "。", \
        "low_stock (list of objects {item, boxes} for entries with fewer than %d boxes, original order), total_value_yuan (sum of boxes times unit price over all entries)" % thr, \
        {"low_stock": [{"item": a, "boxes": b} for a, b, c in items if b < thr], "total_value_yuan": sum(b * c for _, b, c in items)}


def S_tool(r):
    act = r.choice([("weather", {"city": r.choice(CITY), "days": r.randint(1, 7)}), ("calendar_add", {"title": "团队例会", "minutes": r.choice([30, 45, 60])}),
                    ("search_orders", {"customer": r.choice(NAMES), "limit": r.randint(3, 20)})])
    q = {"weather": lambda p: "帮我查一下%s未来%d天的天气。" % (p["city"], p["days"]), "calendar_add": lambda p: "在日历里加一个%s，时长%d分钟。" % (p["title"], p["minutes"]),
         "search_orders": lambda p: "查询客户%s的订单，最多返回%d条。" % (p["customer"], p["limit"])}[act[0]](act[1])
    desc = {"weather": "weather(city: string, days: integer)", "calendar_add": "calendar_add(title: string, minutes: integer)", "search_orders": "search_orders(customer: string, limit: integer)"}
    return "用户请求：" + q + "\n可用工具：weather(city: string, days: integer)；calendar_add(title: string, minutes: integer)；search_orders(customer: string, limit: integer)。", \
        "the tool call as {\"name\": ..., \"arguments\": {...}} using exactly one of the available tools (argument names as listed; title is the event name given in the request)", {"name": act[0], "arguments": act[1]}


def S_parse(r):
    plate = "%s%05d" % (r.choice(["京A", "沪B", "粤C"]), r.randint(0, 99999))
    cost = r.randint(50, 999)
    disc = r.choice([5, 10, 15])
    hrs = r.randint(2, 9)
    return "车牌%s在%s停车场停放%d小时，收费%d元/小时，会员减免%d元。" % (plate, r.choice(CITY), hrs, cost, disc), \
        "plate (string), hours (integer), fee_yuan (integer, hours times rate minus the reduction)", {"plate": plate, "hours": hrs, "fee_yuan": hrs * cost - disc}


def S_schedule(r):
    a, b = sorted(r.sample(range(1, 28), 2))
    n = r.choice(NAMES)
    return "%s在2026年6月%d日到6月%d日期间请假（含首尾两天）。" % (n, a, b), "name (string), start (YYYY-MM-DD), end (YYYY-MM-DD), days (integer, both ends included)", \
        {"name": n, "start": "2026-06-%02d" % a, "end": "2026-06-%02d" % b, "days": b - a + 1}


def S_pair(r):
    it = {x: r.randint(1, 9) for x in r.sample(["苹果", "香蕉", "橙子", "葡萄", "西瓜"], 4)}
    return "清单：" + "、".join("%s%d斤" % t for t in it.items()) + "。每斤加价2元后出售。", \
        "items (object mapping each fruit to its weight in jin), total_weight (integer), heaviest (fruit with the largest weight; if tied, the one listed first)", \
        {"items": it, "total_weight": sum(it.values()), "heaviest": max(it, key=lambda k: (it[k], -list(it).index(k)))}


def S_config2(r):
    a, b, c = r.randint(1, 30), r.randint(31, 90), r.randint(0, 5)
    return "配置变更：将服务超时从%d秒改为%d秒，重试次数设为%d，关闭缓存。" % (a, b, c), "timeout_s (integer, the new value), retries (integer), cache (boolean)", {"timeout_s": b, "retries": c, "cache": False}


def S_tool2(r):
    act = r.choice([("send_message", {"to": r.choice(NAMES), "text": r.choice(["会议改到三点", "报告已发送", "明天请假"])}),
                    ("set_reminder", {"title": r.choice(["交周报", "取快递", "体检"]), "hour": r.randint(0, 23), "minute": r.choice([0, 15, 30, 45])}),
                    ("convert_currency", {"amount": r.randint(10, 900), "from": "CNY", "to": r.choice(["USD", "EUR", "JPY"])})])
    n, a = act
    q = {"send_message": lambda: "给%s发条消息：%s" % (a["to"], a["text"]), "set_reminder": lambda: "在%d点%d分提醒我%s" % (a["hour"], a["minute"], a["title"]),
         "convert_currency": lambda: "把%d元人民币换算成%s" % (a["amount"], {"USD": "美元", "EUR": "欧元", "JPY": "日元"}[a["to"]])}[n]()
    return "用户请求：" + q + "\n可用工具：send_message(to: string, text: string)；set_reminder(title: string, hour: integer, minute: integer)；convert_currency(amount: integer, from: string, to: string)（货币用 ISO 代码，人民币为 CNY）。", \
        "the tool call as {\"name\": ..., \"arguments\": {...}} using exactly one of the available tools", {"name": n, "arguments": a}


STRUCT = {"train": [S_order, S_meeting, S_rank, S_stock, S_tool, S_schedule], "dev": [S_parse, S_config2], "screen": [S_pair, S_tool2]}


# independent re-derivation of the struct keys from the prompt text alone (no access to the generator's data)

def _int(s):
    return int(s)


def struct_derive(t, q):
    m = lambda p: re.search(p, q)
    if t == "S_order":
        g = m(r"客户(\S+?)于2026年(\d+)月(\d+)日在(\S+?)下单，订单号(\d+)，购买商品(\d+)件，单价(\d+)元")
        return {"customer": g[1], "order_id": int(g[5]), "quantity": int(g[6]), "total_yuan": int(g[6]) * int(g[7]), "date": "2026-%s-%s" % (g[2].zfill(2), g[3].zfill(2))}
    if t == "S_meeting":
        g = m(r"：(\S+?)与(\S+?)将于(\d\d):(\d\d)在(\d+)会议室开会，预计(\d+)分钟")
        e = int(g[3]) * 60 + int(g[4]) + int(g[6])
        return {"attendees": [g[1], g[2]], "start": g[3] + ":" + g[4], "end": "%02d:%02d" % divmod(e, 60), "room": int(g[5])}
    if t == "S_rank":
        rows = [(n, int(s)) for n, s in re.findall(r"([^；\s：。]+?)得分(\d+)", q)]
        return {"ranking": [n for n, _ in sorted(rows, key=lambda t: -t[1])], "top_score": max(s for _, s in rows), "average": round(sum(s for _, s in rows) / len(rows), 1)}
    if t == "S_stock":
        rows = [(a, int(b), int(c)) for a, b, c in re.findall(r"([^；\s：。]+?)库存(\d+)箱，单价(\d+)元", q)]
        thr = int(re.search(r"fewer than (\d+) boxes", q)[1])
        return {"low_stock": [{"item": a, "boxes": b} for a, b, c in rows if b < thr], "total_value_yuan": sum(b * c for _, b, c in rows)}
    if t == "S_tool":
        if "天气" in q:
            return {"name": "weather", "arguments": {"city": re.search(r"帮我查一下(\S+?)未来(\d+)天", q)[1], "days": int(re.search(r"未来(\d+)天", q)[1])}}
        if "日历" in q:
            return {"name": "calendar_add", "arguments": {"title": re.search(r"加一个(\S+?)，", q)[1], "minutes": int(re.search(r"时长(\d+)分钟", q)[1])}}
        return {"name": "search_orders", "arguments": {"customer": re.search(r"查询客户(\S+?)的订单", q)[1], "limit": int(re.search(r"最多返回(\d+)条", q)[1])}}
    if t == "S_schedule":
        g = m(r"(\S+?)在2026年6月(\d+)日到6月(\d+)日期间请假")
        a, b = int(g[2]), int(g[3])
        return {"name": g[1], "start": "2026-06-%02d" % a, "end": "2026-06-%02d" % b, "days": b - a + 1}
    if t == "S_parse":
        g = m(r"车牌(\S+?)在\S+?停车场停放(\d+)小时，收费(\d+)元/小时，会员减免(\d+)元")
        return {"plate": g[1], "hours": int(g[2]), "fee_yuan": int(g[2]) * int(g[3]) - int(g[4])}
    if t == "S_config2":
        g = m(r"从(\d+)秒改为(\d+)秒，重试次数设为(\d+)，(关闭|开启)缓存")
        return {"timeout_s": int(g[2]), "retries": int(g[3]), "cache": g[4] == "开启"}
    if t == "S_pair":
        it = {a: int(b) for a, b in re.findall(r"([^：、。\s]+?)(\d+)斤", q.split("清单：")[1].split("。")[0])}
        best = max(it.values())
        return {"items": it, "total_weight": sum(it.values()), "heaviest": next(k for k in it if it[k] == best)}
    if t == "S_tool2":
        if "发条消息" in q:
            g = re.search(r"给(\S+?)发条消息：(\S+)", q)
            return {"name": "send_message", "arguments": {"to": g[1], "text": g[2]}}
        if "提醒我" in q:
            g = re.search(r"在(\d+)点(\d+)分提醒我(\S+)", q)
            return {"name": "set_reminder", "arguments": {"title": g[3], "hour": int(g[1]), "minute": int(g[2])}}
        g = re.search(r"把(\d+)元人民币换算成(\S+?)(?:\n|$)", q)
        return {"name": "convert_currency", "arguments": {"amount": int(g[1]), "from": "CNY", "to": {"美元": "USD", "欧元": "EUR", "日元": "JPY"}[g[2]]}}
    raise KeyError(t)


def retr_derive(t, q):
    body, ques = q.split("\n\n问题：")
    facts = {int(i): f for i, f in re.findall(r"\[(\d+)\] (\S+)", body)}
    work, office, boss, age, void = {}, {}, {}, {}, set()
    for i, f in facts.items():
        if f.startswith("（旧档案"):
            void.add(i); continue
        g = re.fullmatch(r"(\S+?)在(\S+?)工作。", f)
        if g: work[g[1]] = (g[2], i); continue
        g = re.fullmatch(r"(\S+?)的办公地点在(\S+?)。", f)
        if g: office[g[1]] = (g[2], i); continue
        g = re.fullmatch(r"(\S+?)的主管是(\S+?)。", f)
        if g: boss[g[1]] = (g[2], i); continue
        g = re.fullmatch(r"(\S+?)今年(\d+)岁。", f)
        if g: age[g[1]] = (int(g[2]), i)
    ques = ques.strip()
    g = re.fullmatch(r"(\S+?)(?:现在)?在哪里办公？", ques)
    if t in ("Q_place", "Q_contra") and g:
        o, i1 = work[g[1]]
        return {"answer": office[o][0], "cite": sorted([i1, office[o][1]])}
    g = re.fullmatch(r"(\S+?)的主管在哪里办公？", ques)
    if t == "Q_hop3" and g:
        b, i0 = boss[g[1]]
        o, i1 = work[b]
        return {"answer": office[o][0], "cite": sorted([i0, i1, office[o][1]])}
    g = re.fullmatch(r"(\S+?)有几个人？（只写阿拉伯数字）", ques)
    if t == "Q_count" and g:
        hits = [i for (o, i) in ((v[0], v[1]) for v in work.values()) if o == g[1]]
        return {"answer": str(len(hits)), "cite": sorted(hits)}
    g = re.fullmatch(r"(\S+?)和(\S+?)谁的年龄更大？", ques)
    if t == "Q_compare" and g:
        a, b = age[g[1]], age[g[2]]
        return {"answer": g[1] if a[0] > b[0] else g[2], "cite": sorted([a[1], b[1]])}
    raise KeyError(t)


# ---- retrieval ----------------------------------------------------------------------------------------------------

ORG = ["北辰实验室", "海图中心", "星桥小组", "木棉团队", "赤霞部门", "云栈平台"]
PLACE = ["三号楼", "南区仓库", "滨江园区", "西配楼", "地下二层", "东侧塔楼"]
CITE = "在最后一行写 ANSWER: <答案> | <所有用到的事实编号，按从小到大、用英文逗号分隔>。必须列出回答所需的每一条事实。"


def facts_join(r, hops):
    n = 5
    orgs = r.sample(ORG, n)
    places = r.sample(PLACE, n)
    ppl = r.sample(NAMES, n)
    facts = ["%s的办公地点在%s。" % (o, p) for o, p in zip(orgs, places)] + ["%s在%s工作。" % (a, b) for a, b in zip(ppl, orgs)]
    if hops == 3:
        facts += ["%s的主管是%s。" % (o, ppl[(i + 1) % n]) for i, o in enumerate(orgs)]
    r.shuffle(facts)
    return orgs, places, ppl, facts


def num(facts):
    return "\n".join("[%d] %s" % (i + 1, f) for i, f in enumerate(facts))


def Q_place(r):
    orgs, places, ppl, facts = facts_join(r, 2)
    k = r.randrange(5)
    need = sorted([facts.index("%s在%s工作。" % (ppl[k], orgs[k])) + 1, facts.index("%s的办公地点在%s。" % (orgs[k], places[k])) + 1])
    return "根据下面编号的事实回答问题。\n%s\n\n问题：%s在哪里办公？" % (num(facts), ppl[k]), {"answer": places[k], "cite": need}


def Q_hop3(r):
    orgs, places, ppl, facts = facts_join(r, 3)
    k = r.randrange(5)
    boss = ppl[(k + 1) % 5]
    need = sorted([facts.index("%s的主管是%s。" % (orgs[k], boss)) + 1, facts.index("%s在%s工作。" % (boss, orgs[(k + 1) % 5])) + 1, facts.index("%s的办公地点在%s。" % (orgs[(k + 1) % 5], places[(k + 1) % 5])) + 1])
    return "根据下面编号的事实回答问题。\n%s\n\n问题：%s的主管在哪里办公？" % (num(facts), orgs[k]), {"answer": places[(k + 1) % 5], "cite": need}


def Q_count(r):
    orgs = r.sample(ORG, 3)
    ppl = r.sample(NAMES, 7)
    asg = [r.choice(orgs) for _ in ppl]
    facts = ["%s在%s工作。" % t for t in zip(ppl, asg)]
    t = r.choice(orgs)
    return "根据下面编号的事实回答问题。\n%s\n\n问题：%s有几个人？（只写阿拉伯数字）" % (num(facts), t), {"answer": str(asg.count(t)), "cite": sorted(i + 1 for i, a in enumerate(asg) if a == t)}


def Q_contra(r):
    orgs, places, ppl, facts = facts_join(r, 2)
    k = r.randrange(5)
    other = r.choice([x for x in PLACE if x != places[k]])
    facts2 = list(facts)
    facts2.append("（旧档案，已作废）%s的办公地点在%s。" % (orgs[k], other))
    r.shuffle(facts2)
    need = sorted([facts2.index("%s在%s工作。" % (ppl[k], orgs[k])) + 1, facts2.index("%s的办公地点在%s。" % (orgs[k], places[k])) + 1])
    return "根据下面编号的事实回答问题。标注为“已作废”的事实不得使用。\n%s\n\n问题：%s现在在哪里办公？" % (num(facts2), ppl[k]), {"answer": places[k], "cite": need}


def Q_compare(r):
    ppl = r.sample(NAMES, 4)
    ages = r.sample(range(22, 60), 4)
    facts = ["%s今年%d岁。" % t for t in zip(ppl, ages)]
    r.shuffle(facts)
    i, j = r.sample(range(4), 2)
    older = ppl[i] if ages[i] > ages[j] else ppl[j]
    need = sorted([facts.index("%s今年%d岁。" % (ppl[i], ages[i])) + 1, facts.index("%s今年%d岁。" % (ppl[j], ages[j])) + 1])
    return "根据下面编号的事实回答问题。\n%s\n\n问题：%s和%s谁的年龄更大？" % (num(facts), ppl[i], ppl[j]), {"answer": older, "cite": need}


RETR = {"train": [Q_place, Q_hop3, Q_count], "dev": [Q_contra], "screen": [Q_compare]}


# ---- assembly -----------------------------------------------------------------------------------------------------

def simple_family(name, table):
    out = {}
    for si, s in enumerate(SPLITS):
        items = []
        need = QUOTA[name][si]
        tmpl = table[s]
        seen = set()
        k = 0
        while len(items) < need:
            t = k % len(tmpl)
            r = rng(name, s, k)
            k += 1
            if name == "math":
                q, a, chk = tmpl[t](r)
                prompt = q + "\n\nThink step by step if needed. On the last line write exactly: ANSWER: <integer>"
                spec = {"int": int(a), "template": tmpl[t].__name__}
                assert chk() == int(a), "math check failed %s" % tmpl[t].__name__
            elif name == "struct":
                q, keys, ans = tmpl[t](r)
                if ans is None:
                    continue
                prompt = "从下面的信息中提取字段，只输出一个 JSON 对象（不要解释），键为：%s。\n\n%s" % (keys, q)
                spec = {"json": ans, "template": tmpl[t].__name__}
                assert struct_derive(tmpl[t].__name__, prompt) == ans, "struct key disagrees with the text: %s %s" % (tmpl[t].__name__, prompt)
            else:
                q, ans = tmpl[t](r)
                prompt = q + "\n\n" + CITE
                assert retr_derive(tmpl[t].__name__, q) == ans, "retrieval key disagrees with the text: %s" % q
                spec = {"answer": ans["answer"], "cite": ans["cite"], "template": tmpl[t].__name__}
            if prompt in seen:
                continue
            seen.add(prompt)
            items.append({"family": name, "sig": spec["template"], "prompt": prompt, "answer": spec})
        out[s] = items
    return out


def build_all():
    pools = {"code": build_code(), "math": simple_family("math", MATH), "struct": simple_family("struct", STRUCT), "retr": simple_family("retr", RETR)}
    data = {}
    for s in SPLITS:
        items = []
        for f in QUOTA:
            for j, it in enumerate(pools[f][s]):
                items.append(dict(it, id="%s-%s-%04d" % (f, s, j), split=s))
        data[s] = items
    return data


# ---- scoring ------------------------------------------------------------------------------------------------------

def norm(v):
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return round(float(v), 6)
    if isinstance(v, str):
        return v.strip()
    if isinstance(v, list):
        return [norm(x) for x in v]
    if isinstance(v, dict):
        return {str(k): norm(x) for k, x in v.items()}
    return v


def parse_json(text):
    t = re.sub(r"^\x60\x60\x60(?:json)?|\x60\x60\x60$", "", text.strip(), flags=re.M).strip()
    dec = json.JSONDecoder()
    for m in re.finditer(r"\{", t):
        try:
            return dec.raw_decode(t[m.start():])[0]
        except ValueError:
            continue
    return None


def extract(text, lang):
    blocks = re.findall(r"\x60\x60\x60(?:%s)?[^\n]*\n(.*?)\x60\x60\x60" % ("python|py" if lang == "python" else "java"), text, flags=re.S)
    key = "def solve" if lang == "python" else "class Solution"
    blocks = [b for b in blocks if key in b]
    if blocks:
        return blocks[-1]
    i = text.rfind(key)
    return text[i:] if i >= 0 else None


PY_HARNESS = r'''
import json, sys, resource
resource.setrlimit(resource.RLIMIT_AS, (1 << 30, 1 << 30)); resource.setrlimit(resource.RLIMIT_FSIZE, (1 << 20, 1 << 20)); resource.setrlimit(resource.RLIMIT_CPU, (10, 10))
tests = json.load(open(sys.argv[2])); nonce = sys.argv[3]; g = {}
exec(compile(open(sys.argv[1]).read(), "solution", "exec"), g)
ok = 0
for t in tests:
    r = g["solve"](list(t["args"]))
    if json.loads(json.dumps(r)) == t["want"]:
        ok += 1
print("RESULT %s %d %d" % (nonce, ok, len(tests)))
'''


def run_python(src, tests, timeout=12):
    """Runs in the namespace sandbox (sandbox.py; 4090 only, non-root)."""
    import sandbox
    nonce = os.urandom(8).hex()
    rc, out, err = sandbox.run({"s.py": src, "t.json": json.dumps(tests), "h.py": PY_HARNESS},
                               ["/usr/bin/python3", "-I", "-S", "-B", "/work/h.py", "/work/s.py", "/work/t.json", nonce], timeout=timeout)
    return "RESULT %s %d %d" % (nonce, len(tests), len(tests)) in out.splitlines()


def java_main(tests, nonce):
    ret = "int" if isinstance(tests[0]["want"], int) else "int[]"
    ins = ", ".join("{%s}" % ", ".join(map(str, t["args"])) for t in tests)
    exp = ", ".join('"%s"' % (("[" + ",".join(map(str, t["want"])) + "]") if isinstance(t["want"], list) else str(t["want"])) for t in tests)
    return r'''import java.util.*;
public class Main {
  static String show(int x){return Integer.toString(x);}
  static String show(int[] x){StringBuilder b=new StringBuilder("[");for(int i=0;i<x.length;i++){if(i>0)b.append(",");b.append(x[i]);}return b.append("]").toString();}
  public static void main(String[] args){
    int[][] in = { %s };
    String[] exp = { %s };
    int ok = 0;
    for (int i = 0; i < in.length; i++) { try { if (show(Solution.solve(in[i].clone())).equals(exp[i])) ok++; } catch (Throwable t) { } }
    System.out.println("RESULT %s " + ok + " " + in.length);
  }
}
''' % (ins, exp, nonce)


def run_java(src, tests, timeout=40):
    import sandbox
    nonce = os.urandom(8).hex()
    rc, out, err = sandbox.run({"Solution.java": src, "Main.java": java_main(tests, nonce)},
                               ["/bin/sh", "-c", "/usr/bin/javac -J-Xmx256m -encoding UTF-8 -d /tmp Solution.java Main.java && exec /usr/bin/java -Xmx256m -Xss4m -cp /tmp Main"],
                               timeout=timeout, as_limit=False, nproc=256)
    return "RESULT %s %d %d" % (nonce, len(tests), len(tests)) in out.splitlines()


def score(p, text):
    try:
        f, a = p["family"], p["answer"]
        if f == "math":
            m = re.findall(r"ANSWER:\s*\**\s*(-?\d[\d,]*)", text)
            return int(bool(m) and int(m[-1].replace(",", "")) == a["int"])
        if f == "struct":
            g = parse_json(text)
            if not isinstance(g, dict):
                return 0
            return int(norm({k: g.get(k) for k in a["json"]}) == norm(a["json"]))
        if f == "retr":
            m = re.findall(r"ANSWER:\s*(.+?)\s*\|\s*([\d,\s]+)", text)
            if not m:
                return 0
            return int(m[-1][0].strip().strip("<>") == a["answer"] and sorted(int(x) for x in re.findall(r"\d+", m[-1][1])) == a["cite"])
        src = extract(text, a["lang"])
        if src is None:
            return 0
        return int((run_java if a["lang"] == "java" else run_python)(src, a["tests"]))
    except Exception:
        return 0


# ---- checks -------------------------------------------------------------------------------------------------------

def gold_text(p):
    a = p["answer"]
    if p["family"] == "math":
        return "ok\nANSWER: %d" % a["int"]
    if p["family"] == "struct":
        return json.dumps(a["json"], ensure_ascii=False)
    if p["family"] == "retr":
        return "ANSWER: %s | %s" % (a["answer"], ",".join(map(str, a["cite"])))
    if a["lang"] == "python":
        return "\x60\x60\x60python\n%s\x60\x60\x60" % a["src"]
    return None


def selftest():
    data = build_all()
    bad = []
    # determinism
    h1 = hashlib.sha256(json.dumps(build_all(), ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    h0 = hashlib.sha256(json.dumps(data, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    if h0 != h1:
        bad.append("not deterministic")
    for s in SPLITS:
        if len(data[s]) != sum(QUOTA[f][SPLITS.index(s)] for f in QUOTA):
            bad.append("count " + s)
    allp = [p for s in SPLITS for p in data[s]]
    if len({p["id"] for p in allp}) != len(allp) or len({p["prompt"] for p in allp}) != len(allp):
        bad.append("ids or prompts not unique")
    # groups do not cross splits
    for f in QUOTA:
        g = {s: {p["sig"] for p in data[s] if p["family"] == f} for s in SPLITS}
        if any(g[a] & g[b] for a, b in (("train", "dev"), ("train", "screen"), ("dev", "screen"))):
            bad.append("groups cross splits in " + f)
    # prompt skeletons (digits removed) may repeat inside a split but not across splits, except code (same op sequence
    # with other parameters); exact normalised skeletons must not cross splits
    sk = {s: {re.sub(r"-?\d+", "#", p["prompt"]) for p in data[s] if p["family"] != "code"} for s in SPLITS}
    for a, b in (("train", "dev"), ("train", "screen"), ("dev", "screen")):
        if sk[a] & sk[b]:
            bad.append("skeleton shared between %s and %s: %s" % (a, b, list(sk[a] & sk[b])[:2]))
    # two independent implementations agree on 200 random inputs per code problem
    r = rng("agree")
    for p in allp:
        if p["family"] == "code":
            ops = [(o, tuple(q)) for o, q in p["answer"]["ops"]]
            g = {}
            exec(compile(p["answer"]["src"], "ref", "exec"), g)
            for t in p["answer"]["tests"]:
                if g["solve"](list(t["args"])) != t["want"]:
                    bad.append("key mismatch " + p["id"]); break
            for _ in range(200):
                a = [r.randint(-20, 20) for _ in range(r.randint(0, 8))]
                if g["solve"](list(a)) != interp(ops, p["answer"]["agg"], a):
                    bad.append("implementations disagree " + p["id"]); break
    # Java keys fit in int (the reference Java works in int and must not overflow)
    for p in allp:
        if p["family"] == "code" and p["answer"]["lang"] == "java":
            for t in p["answer"]["tests"]:
                vals = t["want"] if isinstance(t["want"], list) else [t["want"]]
                if any(not -2 ** 31 <= v < 2 ** 31 for v in vals):
                    bad.append("int range " + p["id"])
    # scorer: gold passes, corrupted fails (code: only the python ones here, the Java ones are checked by javacheck)
    for p in allp:
        t = gold_text(p)
        if t is None:
            continue
        if not score(p, t):
            bad.append("gold fails " + p["id"])
        if score(p, "") or score(p, t.replace("ANSWER:", "ANSWR:")) and p["family"] in ("math", "retr"):
            bad.append("corrupted passes " + p["id"])
    h = hashlib.sha256(json.dumps(data, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    print("problems %s selftest %s hash %s" % ({s: len(data[s]) for s in SPLITS}, "PASS" if not bad else "FAIL %s" % bad[:6], h))
    return 1 if bad else 0


def mutants_check(n=10 ** 9):
    import lpw_data as D1
    data = build_all()
    probs = [p for s in SPLITS for p in data[s] if p["family"] == "code" and p["answer"]["lang"] == "python"][:n]
    tot = killed = 0
    weak = []
    for p in probs:
        ms = [m for m in D1.mutants(p["answer"]["src"])]
        k = sum(not run_python(m, p["answer"]["tests"]) for m in ms)
        tot += len(ms); killed += k
        if ms and not k:
            weak.append(p["id"])
    print("MUTATION python problems %d: killed %d of %d, problems with no killed mutant %s" % (len(probs), killed, tot, weak))
    return 1 if weak else 0


def javacheck(n):
    """Compile and run the reference Java of the first n Java problems (also validates the harness)."""
    data = build_all()
    probs = [p for s in SPLITS for p in data[s] if p["family"] == "code" and p["answer"]["lang"] == "java"][:n]
    bad = []
    for p in probs:
        ops = [(o, tuple(q)) for o, q in p["answer"]["ops"]]
        src = JAVA_HELPER + java_src(ops, p["answer"]["agg"])
        if not run_java(src, p["answer"]["tests"]):
            bad.append(p["id"])
        wrong = "int[] solve(int[] a) { return new int[]{987654}; }" if p["answer"]["agg"] == "list" else "int solve(int[] a) { return 987654; }"
        if run_java("class Solution { static %s }" % wrong, p["answer"]["tests"]):
            bad.append(p["id"] + " wrong solution accepted")
    print("JAVACHECK %d problems: %s" % (len(probs), "PASS" if not bad else "FAIL %s" % bad[:6]))
    return 1 if bad else 0


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "build":
        d = build_all()
        open(sys.argv[2], "w").write(json.dumps(d, ensure_ascii=False, sort_keys=True))
        print({s: len(d[s]) for s in d}, hashlib.sha256(open(sys.argv[2], "rb").read()).hexdigest())
    elif cmd == "selftest":
        sys.exit(selftest())
    elif cmd == "mutants":
        sys.exit(mutants_check(int(sys.argv[2]) if len(sys.argv) > 2 else 10 ** 9))
    elif cmd == "javacheck":
        sys.exit(javacheck(int(sys.argv[2])))
    elif cmd == "stats":
        d = build_all()
        for s in SPLITS:
            c = {}
            for p in d[s]:
                k = (p["family"], p["sig"] if p["family"] != "code" else p["answer"]["lang"])
                c[k] = c.get(k, 0) + 1
            print(s, {str(k): v for k, v in sorted(c.items())} if s != "train" else {str(k): v for k, v in sorted(c.items()) if k[0] != "code"} or c)
            print("  longest prompt chars", max(len(p["prompt"]) for p in d[s]))

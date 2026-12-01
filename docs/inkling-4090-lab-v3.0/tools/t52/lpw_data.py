#!/usr/bin/env python3
"""T52 LPW00 data contract, pilot part: 128 verifiable problems, generated from fixed seeds (stdlib only, no downloads).
usage: lpw_data.py gen OUT.jsonl | check FILE.jsonl | selftest
Quota (LPW 7.1 weights): code 48, math 32, structured 32, retrieval 16. Greedy, one answer per problem. The ids, prompts and
answers are determined by SEED; the LPW03 training split is NOT defined here (its templates will be different ones).
Scoring (frozen before any generation): math = the integer on the last 'ANSWER:' line; struct = the JSON object with the
requested keys, equal after normalisation; retr = the answer string and the cited fact numbers; code = the last python
code block, executed in a subprocess with CPU / memory / file limits and a timeout, must pass every hidden test.
Invalid or missing output counts as a failure. Scores are 0 / 1; no partial credit.
"""
import ast
import hashlib
import json
import os
import random
import re
import subprocess
import sys
import tempfile

SEED = 20261201
QUOTA = {"math": 32, "code": 48, "struct": 32, "retr": 16}


def rng_for(family, i, salt=""):
    return random.Random("%d:%s:%d:%s" % (SEED, family, i, salt))


# ---- math -----------------------------------------------------------------------------------------------------

def m_linear(r):
    while True:
        a, b, c, d = (r.randint(2, 9) for _ in range(4))
        x, y = r.randint(-9, 9), r.randint(-9, 9)
        det = a * d - b * c
        if det and (x, y) != (0, 0):
            break
    e, f = a * x + b * y, c * x + d * y
    return ("Solve the system: %dx + %dy = %d and %dx + %dy = %d. Compute 3x - 2y." % (a, b, e, c, d, f), 3 * x - 2 * y)


def m_recur(r):
    p, q, m, n, a = r.randint(3, 9), r.randint(2, 20), r.randint(50, 200), r.randint(6, 12), r.randint(1, 30)
    v = a
    for _ in range(n):
        v = (v * p + q) % m
    return ("A sequence starts at a0 = %d and a_{k+1} = (%d * a_k + %d) mod %d. What is a_%d?" % (a, p, q, m, n), v)


def m_digits(r):
    n = r.randint(10**5, 10**7)
    s = sum(int(c) for c in str(n))
    return ("Let S be the sum of the decimal digits of %d. Compute S squared plus the last digit of %d." % (n, n), s * s + n % 10)


def m_base(r):
    b = r.randint(3, 9)
    d = [r.randint(0, b - 1) for _ in range(5)]
    if d[0] == 0:
        d[0] = 1
    n = int("".join(map(str, d)), b)
    return ("The number %s is written in base %d. Convert it to base 10 and then subtract %d." % ("".join(map(str, d)), b, 17), n - 17)


def m_word(r):
    price, qty, disc = r.randint(12, 90), r.randint(3, 12), r.choice([10, 20, 25])
    fee = r.randint(5, 30)
    total = price * qty * (100 - disc) // 100 + fee if price * qty * (100 - disc) % 100 == 0 else None
    if total is None:
        return m_word(r)
    return ("A shop sells an item for %d yuan. A customer buys %d of them with a %d%% discount and pays %d yuan shipping. "
            "How many yuan does the customer pay in total?" % (price, qty, disc, fee), total)


def m_grid(r):
    n, k = r.randint(3, 8), r.randint(2, 4)
    import math
    return ("How many ways are there to choose %d items from %d distinct items and then order the chosen items in a row? "
            "Give the integer." % (k, n + k), math.comb(n + k, k) * math.factorial(k))


def m_mod(r):
    a, b, m, k = r.randint(2, 30), r.randint(5, 40), r.randint(7, 97), r.randint(2, 20)
    return ("Compute ((%d to the power %d) mod %d) times %d, then take the remainder modulo 1000." % (a, b, m, k),
            (pow(a, b, m) * k) % 1000)


MATH = [m_linear, m_recur, m_digits, m_base, m_word, m_grid, m_mod]

# ---- structured -----------------------------------------------------------------------------------------------

SURNAMES = ["赵", "钱", "孙", "李", "周", "吴", "郑", "王", "冯", "陈"]
GIVEN = ["晓明", "丽华", "建国", "思远", "雨桐", "海涛", "静怡", "志强", "若曦", "浩然"]
CITIES = ["杭州", "成都", "武汉", "西安", "苏州", "长沙"]


def s_order(r):
    name = r.choice(SURNAMES) + r.choice(GIVEN)
    oid, qty, price, day = r.randint(10**5, 10**6 - 1), r.randint(1, 20), r.randint(5, 300), r.randint(1, 28)
    city = r.choice(CITIES)
    text = ("订单记录：客户%s于2026年%d月%d日在%s下单，订单号为%d，购买商品%d件，单价%d元，备注：包装完好，勿加冰。" %
            (name, r.randint(1, 12), day, city, oid, qty, price))
    mm = int(re.search(r"年(\d+)月", text).group(1))
    ans = {"customer": name, "order_id": oid, "quantity": qty, "total_yuan": qty * price, "date": "2026-%02d-%02d" % (mm, day)}
    return ("Read the Chinese record and output ONLY a JSON object with keys customer (string), order_id (integer), quantity (integer), "
            "total_yuan (integer, quantity times unit price), date (YYYY-MM-DD).\n\n" + text, ans)


def s_meeting(r):
    a, b = r.choice(SURNAMES) + r.choice(GIVEN), r.choice(SURNAMES) + r.choice(GIVEN)
    h, m, dur, room = r.randint(8, 17), r.choice([0, 15, 30, 45]), r.choice([30, 45, 60, 90]), r.randint(101, 599)
    start = "%02d:%02d" % (h, m)
    endm = h * 60 + m + dur
    text = "会议通知：%s与%s将于明天%s在%d会议室开会，预计%d分钟，请提前5分钟到场，水杯自备。" % (a, b, start, room, dur)
    ans = {"attendees": [a, b], "start": start, "end": "%02d:%02d" % (endm // 60, endm % 60), "room": room}
    return ("Output ONLY a JSON object with keys attendees (list of names in order), start (HH:MM), end (HH:MM, start plus the duration), "
            "room (integer).\n\n" + text, ans)


def s_sort(r):
    names = r.sample(GIVEN, 5)
    scores = r.sample(range(40, 100), 5)
    text = "；".join("%s得分%d" % (n, s) for n, s in zip(names, scores))
    ranked = [n for s, n in sorted(zip(scores, names), reverse=True)]
    return ("Output ONLY a JSON object with keys ranking (list of names from highest to lowest score) and top_score (integer).\n\n" + text,
            {"ranking": ranked, "top_score": max(scores)})


def s_filter(r):
    items = [(r.choice(["螺丝", "垫片", "轴承", "弹簧", "螺母"]), r.randint(1, 50), r.randint(1, 9)) for _ in range(6)]
    text = "；".join("%s库存%d箱单价%d元" % it for it in items)
    thr = r.choice([15, 20, 25])
    kept = [{"item": a, "boxes": b} for a, b, c in items if b >= thr]
    return ("From the inventory list, output ONLY a JSON object with key low_stock (list of objects {item, boxes} for every entry whose "
            "boxes are at least %d, in the original order) and key total_boxes (sum over ALL entries).\n\n" % thr + text,
            {"low_stock": kept, "total_boxes": sum(b for _, b, _ in items)})


STRUCT = [s_order, s_meeting, s_sort, s_filter]

# ---- retrieval ------------------------------------------------------------------------------------------------

ORGS = ["北辰实验室", "海图中心", "星桥小组", "木棉团队", "赤霞部门", "云栈平台"]
PLACES = ["三号楼", "南区仓库", "滨江园区", "西配楼", "地下二层", "东侧塔楼"]


def q_join(r):
    n = r.randint(5, 7)
    orgs = r.sample(ORGS, n if n <= len(ORGS) else len(ORGS))
    places = r.sample(PLACES, len(orgs))
    people = r.sample([x + y for x in SURNAMES for y in GIVEN], len(orgs))
    facts = []
    target = r.randrange(len(orgs))
    for i, (o, p) in enumerate(zip(orgs, places)):
        facts.append("%s的办公地点在%s。" % (o, p))
    persons = list(zip(people, orgs))
    r.shuffle(persons)
    facts += ["%s在%s工作。" % (pp, oo) for pp, oo in persons]
    r.shuffle(facts)
    lines = ["[%d] %s" % (i + 1, f) for i, f in enumerate(facts)]
    person, org = persons[target % len(persons)]
    place = places[orgs.index(org)]
    cite = sorted(i + 1 for i, f in enumerate(facts) if f.startswith(org) or f == "%s在%s工作。" % (person, org))
    question = ("根据下面编号的事实，回答：%s在哪里办公？\n要求：最后一行写成 ANSWER: <地点> | <事实编号，用逗号分隔，例如 2,5>\n\n" % person + "\n".join(lines))
    return question, {"place": place, "cite": cite}


RETR = [q_join]

# ---- code -----------------------------------------------------------------------------------------------------
# every (template, variant) pair is a different problem: constants are part of the statement and of the reference source.


def c_rle(v, r):
    k = 2 + v
    src = '''def solve(s):
    out, i = [], 0
    while i < len(s):
        j = i
        while j < len(s) and s[j] == s[i]:
            j += 1
        n = j - i
        out.append(s[i] if n < %d else s[i] + str(n))
        i = j
    return "".join(out)
''' % k
    st = ("Write solve(s): run-length encode the string s. A run of length n of a character c becomes c followed by n, but runs shorter "
          "than %d characters are written unchanged (every character of the run as is)." % k)
    return st, src, lambda r: ["".join(r.choice("abc") * r.randint(1, 5) for _ in range(r.randint(1, 6)))]


def c_merge(v, r):
    gap = v
    src = '''def solve(iv):
    iv = sorted([list(x) for x in iv])
    out = []
    for a, b in iv:
        if out and a <= out[-1][1] + %d:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out
''' % gap
    st = ("Write solve(intervals): merge closed integer intervals [a, b] (a <= b). Two intervals belong together when the next start is at "
          "most %d greater than the previous merged end (so %d means they must touch or overlap). Return the merged intervals sorted by start." % (gap, gap))
    return st, src, lambda r: [[[a, a + r.randint(0, 8)] for a in (r.randint(0, 40) for _ in range(r.randint(1, 8)))]]


def c_caesar(v, r):
    k = 3 + v * 4
    src = '''def solve(s):
    r = []
    for ch in s:
        if ch.islower() and ch.isascii():
            r.append(chr((ord(ch) - 97 + %d) %% 26 + 97))
        else:
            r.append(ch)
    return "".join(r)
''' % k
    st = "Write solve(s): shift the ASCII lowercase letters of s forward by %d positions with wrap-around (a-z only); leave all other characters unchanged." % k
    return st, src, lambda r: ["".join(r.choice("abcxyzABC 12") for _ in range(r.randint(3, 20)))]


def c_window(v, r):
    op, w = ["max", "min", "sum"][v % 3], 2 + v // 3
    src = "def solve(a):\n    return [%s(a[i:i + %d]) for i in range(len(a) - %d + 1)] if len(a) >= %d else []\n" % (op, w, w, w)
    st = ("Write solve(a): return the list of the %s of every window of %d consecutive elements of the list of integers a (an empty list if a has fewer than %d elements)." % (op, w, w))
    return st, src, lambda r: [[r.randint(-20, 20) for _ in range(r.randint(1, 12))]]


def c_inv(v, r):
    d = v % 5
    src = "def solve(a):\n    return sum(1 for i in range(len(a)) for j in range(i + 1, len(a)) if a[i] - a[j] > %d)\n" % d
    st = "Write solve(a): the number of index pairs i < j with a[i] - a[j] strictly greater than %d." % d
    return st, src, lambda r: [[r.randint(0, 20) for _ in range(r.randint(1, 12))]]


def c_rotate(v, r):
    k, cw = 1 + v % 3, v % 2 == 0
    body = "m = [list(row) for row in zip(*m[::-1])]" if cw else "m = [list(row) for row in zip(*m)][::-1]"
    src = "def solve(m):\n    for _ in range(%d):\n        %s\n    return m\n" % (k, body)
    st = "Write solve(m): rotate the matrix m (list of rows) %s by 90 degrees %d time(s) and return it as a list of lists." % ("clockwise" if cw else "counter-clockwise", k)
    return st, src, lambda r: [[[r.randint(0, 9) for _ in range(c)] for _ in range(rr)] for rr, c in [(r.randint(1, 4), r.randint(1, 4))]]


def c_prefix(v, r):
    suffix, nocase, cap = v % 2 == 1, (v // 2) % 2 == 1, 99
    if v == 4:
        suffix, nocase, cap = False, False, 3
    src = '''def solve(xs):
    xs = [%s for x in xs]
    if not xs:
        return ""
    s = min(xs, key=len)
    n = 0
    while n < len(s) and n < %d and all(x[%s] == s[%s] for x in xs):
        n += 1
    return %s
''' % ("x.lower()" if nocase else "x", cap, "-1 - n" if suffix else "n", "-1 - n" if suffix else "n", "(s[len(s) - n:] if n else '')" if suffix else "s[:n]")
    st = "Write solve(xs): the longest common %s%s of the list of strings xs%s (empty string if there is none or the list is empty)." % ("suffix" if suffix else "prefix", (" of at most %d characters" % cap) if cap != 99 else "", ", comparing case-insensitively and returning the lowercase form" if nocase else "")
    return st, src, lambda r: [["".join(r.choice("abAB") for _ in range(r.randint(0, 4))) + r.choice(["ing", "end", "x"]) for _ in range(r.randint(0, 4))]]


def c_balanced(v, r):
    pairs = {")": "(", "]": "[", "}": "{"}
    if v % 2 == 1:
        pairs[">"] = "<"
    depth = [0, 3, 2, 4, 1][v]
    check = "            if len(st) > %d:\n                return False\n" % depth if depth else ""
    src = '''def solve(s):
    pairs = %r
    st = []
    for ch in s:
        if ch in pairs.values():
            st.append(ch)
%s        elif ch in pairs:
            if not st or st.pop() != pairs[ch]:
                return False
    return not st
''' % (pairs, check)
    st = ("Write solve(s): True if the brackets in s are balanced and properly nested. Bracket types: %s. %sAll other characters are ignored. Return a bool."
          % (", ".join("%s%s" % (b, c) for c, b in pairs.items()), ("The nesting depth must not exceed %d (deeper is False). " % depth) if depth and depth != 99 else ""))
    closer = {v: k for k, v in pairs.items()}

    def gen(r):
        mode = r.randint(0, 2)
        if mode == 0:
            return ["".join(r.choice("()[]{}<>a") for _ in range(r.randint(0, 12)))]
        d = r.randint(1, 6)
        opens = [r.choice(list(pairs.values())) for _ in range(d)]
        s = "".join(opens) + "".join(closer[o] for o in reversed(opens))
        s = "a" * r.randint(0, 2) + s + "b" * r.randint(0, 2)
        if mode == 2 and s:
            i = r.randrange(len(s))
            s = s[:i] + r.choice("()[]{}<>") + s[i + 1:]
        return [s]
    return st, src, gen


def c_base(v, r):
    b = [2, 3, 7, 12, 16][v]
    src = '''def solve(n):
    if n == 0:
        return "0"
    out = []
    while n:
        out.append("0123456789ABCDEF"[n %% %d])
        n //= %d
    return "".join(reversed(out))
''' % (b, b)
    st = "Write solve(n): the representation of the non-negative integer n in base %d as a string with uppercase digits 0-9A-F." % b
    return st, src, lambda r: [r.randint(0, 100000)]


def c_pairs(v, r):
    t = 4 + v
    diff = v % 2 == 1
    cond = "abs(a[i] - a[j]) == %d" % t if diff else "a[i] + a[j] == %d" % t
    src = "def solve(a):\n    return sorted([i, j] for i in range(len(a)) for j in range(i + 1, len(a)) if %s)\n" % cond
    st = "Write solve(a): the list of all index pairs [i, j] with i < j and %s, sorted lexicographically." % ("|a[i] - a[j]| == %d" % t if diff else "a[i] + a[j] == %d" % t)
    return st, src, lambda r: [[r.randint(0, 9) for _ in range(r.randint(1, 10))]]


CODE = [("rle", c_rle), ("merge", c_merge), ("caesar", c_caesar), ("window", c_window), ("inv", c_inv), ("rotate", c_rotate),
        ("prefix", c_prefix), ("balanced", c_balanced), ("base", c_base), ("pairs", c_pairs)]


def code_problem(i, r):
    name, fn = CODE[i % len(CODE)]
    variant = i // len(CODE)
    statement, src, gen = fn(variant, r)
    g = {}
    exec(compile(src, "ref", "exec"), g)
    tests, seen = [], set()
    while len(tests) < 12:
        args = gen(r)
        key = json.dumps(args)
        if key in seen and len(seen) < 200:
            continue
        seen.add(key)
        want = json.loads(json.dumps(g["solve"](*json.loads(key))))
        tests.append({"args": args, "want": want})
    prompt = ("%s\nReply with one Python code block that defines the function solve exactly as specified (standard library only; do not read input or print)."
              % statement)
    return prompt, {"name": name, "variant": variant, "src": src, "tests": tests}


# ---- assembly -------------------------------------------------------------------------------------------------

def problem(family, i):
    r = rng_for(family, i)
    if family == "math":
        q, a = MATH[i % len(MATH)](r)
        return ("%s\n\nThink step by step if needed. On the last line write exactly: ANSWER: <integer>" % q), {"int": int(a)}
    if family == "struct":
        q, a = STRUCT[i % len(STRUCT)](r)
        return q, {"json": a}
    if family == "retr":
        q, a = RETR[0](r)
        return q, a
    return code_problem(i, r)


def build():
    out = []
    for family, n in QUOTA.items():
        for i in range(n):
            prompt, spec = problem(family, i)
            group = family + ":" + (spec["name"] + str(spec["variant"]) if family == "code" else str(i % {"math": len(MATH), "struct": len(STRUCT), "retr": 1}[family]))
            out.append({"id": "%s-%03d" % (family, i), "family": family, "group": group, "prompt": prompt, "answer": spec})
    ids = [p["id"] for p in out]
    assert len(ids) == len(set(ids)) == sum(QUOTA.values())
    prompts = [p["prompt"] for p in out]
    dup = sorted({p for p in prompts if prompts.count(p) > 1})
    assert not dup, "duplicate prompts: %s" % [d[:80] for d in dup[:5]]
    return out


# ---- scoring --------------------------------------------------------------------------------------------------

def last_int(text):
    m = re.findall(r"ANSWER:\s*\**\s*(-?\d[\d,]*)", text)
    return int(m[-1].replace(",", "")) if m else None


def parse_json(text):
    t = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
    for m in re.finditer(r"\{", t):
        dec = json.JSONDecoder()
        try:
            return dec.raw_decode(t[m.start():])[0]
        except ValueError:
            continue
    return None


def norm(v):
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        return v.strip()
    if isinstance(v, list):
        return [norm(x) for x in v]
    if isinstance(v, dict):
        return {str(k): norm(x) for k, x in v.items()}
    return v


def extract_code(text):
    blocks = re.findall(r"```(?:python|py)?\s*\n(.*?)```", text, flags=re.S)
    blocks = [b for b in blocks if "def solve" in b]
    if blocks:
        return blocks[-1]
    i = text.rfind("def solve")
    return text[i:] if i >= 0 else None


HARNESS = r'''
import json, sys, resource
resource.setrlimit(resource.RLIMIT_AS, (1 << 30, 1 << 30))
resource.setrlimit(resource.RLIMIT_FSIZE, (1 << 20, 1 << 20))
resource.setrlimit(resource.RLIMIT_CPU, (10, 10))
resource.setrlimit(resource.RLIMIT_NPROC, (0, 0)) if hasattr(resource, "RLIMIT_NPROC") else None
tests = json.load(open(sys.argv[2]))
src = open(sys.argv[1]).read()
g = {}
exec(compile(src, "solution", "exec"), g)
ok = 0
for t in tests:
    got = g["solve"](*t["args"])
    if json.loads(json.dumps(got)) == t["want"]:
        ok += 1
print("RESULT %d %d" % (ok, len(tests)))
'''


def run_code(src, tests, timeout=12):
    with tempfile.TemporaryDirectory() as d:
        sol, tf, hp = os.path.join(d, "s.py"), os.path.join(d, "t.json"), os.path.join(d, "h.py")
        open(sol, "w").write(src)
        json.dump(tests, open(tf, "w"))
        open(hp, "w").write(HARNESS)
        try:
            p = subprocess.run([sys.executable, "-I", "-S", "-B", hp, sol, tf], cwd=d, capture_output=True, text=True,
                               timeout=timeout, env={"PATH": "/usr/bin:/bin", "HOME": d})
        except subprocess.TimeoutExpired:
            return False
        m = re.search(r"RESULT (\d+) (\d+)", p.stdout)
        return bool(m) and m.group(1) == m.group(2)


def score(prob, text):
    """1 if the answer is right, else 0. Never raises."""
    try:
        fam, a = prob["family"], prob["answer"]
        if fam == "math":
            got = last_int(text)
            return int(got is not None and got == a["int"])
        if fam == "struct":
            got = parse_json(text)
            if not isinstance(got, dict):
                return 0
            want = a["json"]
            return int(norm({k: got.get(k) for k in want}) == norm(want))
        if fam == "retr":
            m = re.findall(r"ANSWER:\s*(.+?)\s*\|\s*([\d,\s]+)", text)
            if not m:
                return 0
            place, cite = m[-1]
            nums = sorted(int(x) for x in re.findall(r"\d+", cite))
            return int(place.strip().strip("<>") == a["place"] and nums == a["cite"])
        if fam == "code":
            src = extract_code(text)
            return int(src is not None and run_code(src, a["tests"]))
    except Exception:
        return 0
    return 0


# ---- mutation control (code problems) -------------------------------------------------------------------------

MUTANT_OPS = [(" < ", " <= "), (" <= ", " < "), (" > ", " >= "), (" == ", " != "), (" + 1", " + 2"), (" - 1", " - 2"), (" max(", " min("),
              ("[::-1]", "[::1]"), ("not st or", "st or"), (" != ", " == "), ("return not st", "return bool(st)"),
              ("sorted(", "list("), ("<= ", "< ")]


def mutants(src):
    out = []
    for m in re.finditer(r"(?<![\w.])(\d+)(?![\w.])", src):
        out.append(src[:m.start()] + str(int(m.group(1)) + 1) + src[m.end():])
    for a, b in MUTANT_OPS:
        for i in range(src.count(a)):
            parts = src.split(a)
            out.append(a.join(parts[:i + 1]) + b + a.join(parts[i + 1:]))
    return [s for s in dict.fromkeys(out) if s != src]


def mutation_test():
    """Every code problem must kill at least one mutant (the hidden tests discriminate). Kill rates are reported."""
    tot = killed = 0
    weak = []
    for p in build():
        if p["family"] != "code":
            continue
        ms = mutants(p["answer"]["src"])
        k = 0
        for s in ms:
            r = run_code(s, p["answer"]["tests"], timeout=5)
            k += not r
        tot += len(ms); killed += k
        if not k:
            weak.append(p["id"])
        print(p["id"], p["group"], "killed %d of %d" % (k, len(ms)), flush=True)
    print("MUTATION total killed %d of %d, problems with no killed mutant: %s %s" % (killed, tot, weak, "PASS" if not weak else "FAIL"))
    return 1 if weak else 0


# ---- self test --------------------------------------------------------------------------------------------------

def gold(p):
    a = p["answer"]
    if p["family"] == "math":
        return "work...\nANSWER: %d" % a["int"]
    if p["family"] == "struct":
        return "```json\n%s\n```" % json.dumps(a["json"], ensure_ascii=False)
    if p["family"] == "retr":
        return "ANSWER: %s | %s" % (a["place"], ",".join(map(str, a["cite"])))
    return "```python\n%s\n```" % a["src"]


def broken(p):
    a = p["answer"]
    if p["family"] == "math":
        return "ANSWER: %d" % (a["int"] + 1)
    if p["family"] == "struct":
        b = dict(a["json"])
        k = sorted(b)[0]
        b[k] = "wrong" if not isinstance(b[k], int) else b[k] + 1
        return json.dumps(b, ensure_ascii=False)
    if p["family"] == "retr":
        return "ANSWER: %s | %s" % (a["place"] + "x", ",".join(map(str, a["cite"])))
    return "```python\ndef solve(*a):\n    return None\n```"


def selftest():
    probs = build()
    assert build()[5]["prompt"] == probs[5]["prompt"], "not deterministic"
    bad = []
    for p in probs:
        if not score(p, gold(p)):
            bad.append(("gold fails", p["id"]))
        if score(p, broken(p)):
            bad.append(("broken passes", p["id"]))
        if score(p, ""):
            bad.append(("empty passes", p["id"]))
    h = hashlib.sha256(json.dumps(probs, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    print("problems %d (%s) selftest %s hash %s" % (len(probs), QUOTA, "PASS" if not bad else "FAIL %s" % bad[:6], h))
    return 1 if bad else 0


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "gen":
        probs = build()
        with open(sys.argv[2], "w") as f:
            for p in probs:
                f.write(json.dumps(p, ensure_ascii=False, sort_keys=True) + "\n")
        print(len(probs), hashlib.sha256(open(sys.argv[2], "rb").read()).hexdigest())
    elif cmd == "selftest":
        sys.exit(selftest())
    elif cmd == "mutants":
        sys.exit(mutation_test())
    elif cmd == "check":
        probs = [json.loads(l) for l in open(sys.argv[2])]
        print("problems", len(probs), "equal to build()", probs == build())
        sys.exit(0 if probs == build() else 1)

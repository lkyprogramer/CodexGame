#!/usr/bin/env python3
"""T52 LPW07 sealed test set: 768 problems for the H1 confirmation (stdlib only, fixed seed).
usage: lpw_data3.py build OUT.json | selftest | stats | hash
The set reuses lpw_data2's problem format and scorer (same families, prompts' instructions, answer specs and score())
but no problem template of it: code problems use only pipeline signatures that occur in no split of lpw_data2 (at most
2 problems per signature), and math / struct / retrieval use new generators (names and digit-free prompt skeletons
disjoint from lpw_data2 and lpw_data). Every key is produced by one reference and checked at build time against an
independent re-derivation (math: second algorithm; struct / retrieval: parsed back from the prompt text alone).
Quota (LPW v1 doc 10.3 with LPW03's discordance q ~ 0.098: about 80% power for +2.8 pp, one-sided 5%): code 288,
math 192, struct 192, retrieval 96, the same 3 : 2 : 2 : 1 weights as LPW03's screen. Nothing here uses a model.
Sealed: the build hash is frozen in the LPW07 contract before any model sees the set; the set is opened once, for the
confirmation run, and is never used for training, tuning or checkpoint choice.
"""
import hashlib
import importlib.util
import json
import math
import random
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SEED = 20261204
QUOTA = {"code": 288, "math": 192, "struct": 192, "retr": 96}
SPLIT = "test"


def _mod(name):
    m = sys.modules.get(name)
    if m is None:
        spec = importlib.util.spec_from_file_location(name, HERE / f"{name}.py")
        m = importlib.util.module_from_spec(spec)
        sys.modules[name] = m
        spec.loader.exec_module(m)
    return m


D2 = _mod("lpw_data2")


def rng(*key):
    return random.Random("%d:%s" % (SEED, ":".join(map(str, key))))


# ---- math (new generators: answer, independent check) ---------------------------------------------------------------

def M_sumdiv(r):
    n = r.randint(100, 2000)

    def chk():   # multiplicative formula over the prime factorisation
        tot, m, p = 1, n, 2
        while p * p <= m:
            s, pk = 1, 1
            while m % p == 0:
                m //= p
                pk *= p
                s += pk
            tot *= s
            p += 1
        return tot * (m + 1 if m > 1 else 1)
    return ("What is the sum of all positive divisors of %d (1 and %d included)?" % (n, n), sum(d for d in range(1, n + 1) if n % d == 0), chk)


def M_primes(r):
    a = r.randint(1, 300)
    b = a + r.randint(40, 200)

    def chk():   # sieve of Eratosthenes
        s = [False, False] + [True] * (b - 1)
        for i in range(2, math.isqrt(b) + 1):
            if s[i]:
                s[i * i::i] = [False] * len(s[i * i::i])
        return sum(s[a:b + 1])
    return ("How many prime numbers p satisfy %d <= p <= %d?" % (a, b), sum(1 for x in range(max(a, 2), b + 1) if all(x % d for d in range(2, math.isqrt(x) + 1))), chk)


def M_arith(r):
    a, d, n = r.randint(-20, 20), r.choice([v for v in range(-6, 10) if v]), r.randint(5, 30)
    step = "%d more" % d if d > 0 else "%d less" % -d
    return ("An arithmetic sequence starts with %d, and every term is %s than the term before it. What is the sum of its first %d terms?" % (a, step, n),
            sum(a + i * d for i in range(n)), lambda: n * (2 * a + (n - 1) * d) // 2)


def M_trailing(r):
    n = r.randint(20, 400)
    z, p = 0, 5
    while p <= n:
        z += n // p
        p *= 5

    def chk():   # count the zeros of the factorial itself
        s = str(math.factorial(n))
        return len(s) - len(s.rstrip("0"))
    return ("How many zeros are at the end of the decimal representation of %d! (the factorial of %d)?" % (n, n), z, chk)


def M_lattice(r):
    N = r.randint(10, 300)
    brute = sum(1 for x in range(-20, 21) for y in range(-20, 21) if x * x + y * y <= N)
    return ("How many points (x, y) with integer coordinates satisfy x^2 + y^2 <= %d?" % N, brute,
            lambda: sum(2 * math.isqrt(N - x * x) + 1 for x in range(-math.isqrt(N), math.isqrt(N) + 1)))


def M_collatz(r):
    n = r.randint(6, 400)

    def steps(v):
        k = 0
        while v != 1:
            v = v // 2 if v % 2 == 0 else 3 * v + 1
            k += 1
        return k

    def chk():   # trajectory list, then its length
        path = [n]
        while path[-1] != 1:
            v = path[-1]
            path.append((v >> 1) if not v & 1 else v + v + v + 1)
        return len(path) - 1
    return ("Start with %d. Repeatedly replace the number by half of it if it is even, or by three times it plus one if it is odd. "
            "How many replacements are needed to reach 1?" % n, steps(n), chk)


MATH = [M_sumdiv, M_primes, M_arith, M_trailing, M_lattice, M_collatz]

# ---- struct (new generators, keys parsed back from the text) --------------------------------------------------------

NAMES = D2.NAMES
AIR = ["上海", "北京", "广州", "深圳", "重庆", "青岛", "厦门", "昆明"]
COMP = ["华辰科技", "远帆物流", "青禾食品", "启明教育", "海蓝贸易", "云杉设计"]
SUBJ = ["语文", "数学", "英语", "物理", "化学"]
LANG = {"en": "英文", "fr": "法文", "de": "德文", "ja": "日文", "ko": "韩文", "es": "西班牙文"}
PHRASE = ["欢迎光临", "请稍等", "谢谢合作", "会议已取消", "今天放假", "请出示证件", "电梯维修中", "注意安全"]
ARTIST = ["周深", "李健", "王菲", "陈奕迅", "许巍", "朴树", "张学友", "莫文蔚"]


def S_flight(r):
    fl = "%s%d" % (r.choice(["MU", "CA", "CZ", "HU", "ZH"]), r.randint(1000, 9999))
    mo, d, h, mi = r.randint(1, 12), r.randint(1, 28), r.randint(0, 23), r.choice(range(0, 60, 5))
    a, b = r.sample(AIR, 2)
    seat = "%d%s" % (r.randint(1, 60), r.choice("ABCDEFK"))
    return "航班%s于2026年%d月%d日%02d:%02d从%s起飞，飞往%s，旅客座位%s。" % (fl, mo, d, h, mi, a, b, seat), \
        "flight (string), date (YYYY-MM-DD), departure (HH:MM), origin (string), destination (string), seat (string)", \
        {"flight": fl, "date": "2026-%02d-%02d" % (mo, d), "departure": "%02d:%02d" % (h, mi), "origin": a, "destination": b, "seat": seat}


def S_invoice(r):
    s, b = r.sample(COMP, 2)
    amt, rate, mo, d = r.randint(10, 900) * 100, r.choice([3, 6, 9, 13]), r.randint(1, 12), r.randint(1, 28)
    tax = amt * rate // 100
    return "发票信息：%s向%s开具发票，不含税金额%d元，税率%d%%，开票日期2026年%d月%d日。" % (s, b, amt, rate, mo, d), \
        "seller (string), buyer (string), tax_yuan (integer, the amount times the rate), total_yuan (integer, the amount plus the tax), date (YYYY-MM-DD)", \
        {"seller": s, "buyer": b, "tax_yuan": tax, "total_yuan": amt + tax, "date": "2026-%02d-%02d" % (mo, d)}


def S_sensor(r):
    dev = "%s-%03d" % (r.choice(["TH", "PX", "EV"]), r.randint(1, 999))
    t, hum, bat, tl, bl = r.randint(0, 50), r.randint(10, 95), r.randint(1, 60), r.choice([30, 35, 40]), r.choice([10, 15, 20])
    return "设备%s上报：温度%d度，湿度%d%%，电量%d%%。告警规则：温度高于%d度或电量低于%d%%时告警。" % (dev, t, hum, bat, tl, bl), \
        "device (string), temperature (integer), battery (integer, percent), alarm (boolean, true when the rule triggers)", \
        {"device": dev, "temperature": t, "battery": bat, "alarm": t > tl or bat < bl}


def S_grades(r):
    n = r.choice(NAMES)
    subs = r.sample(SUBJ, 3)
    sc = [r.randint(50, 100) for _ in subs]
    return "成绩单：%s%s。" % (n, "，".join("%s%d分" % t for t in zip(subs, sc))), \
        "name (string), total (integer), best_subject (the subject with the highest score; if tied, the one listed first), passed (boolean, true when every score is at least 60)", \
        {"name": n, "total": sum(sc), "best_subject": subs[sc.index(max(sc))], "passed": min(sc) >= 60}


def S_tool3(r):
    kind = r.choice(["book_room", "translate", "play_music"])
    if kind == "book_room":
        mo, d = r.randint(1, 12), r.randint(1, 28)
        a = {"room": r.randint(101, 899), "date": "2026-%02d-%02d" % (mo, d), "hours": r.randint(1, 4)}
        q = "帮我预订%d会议室，日期是2026年%d月%d日，使用%d小时。" % (a["room"], mo, d, a["hours"])
    elif kind == "translate":
        a = {"text": r.choice(PHRASE), "target": r.choice(sorted(LANG))}
        q = "把“%s”翻译成%s。" % (a["text"], LANG[a["target"]])
    else:
        a = {"artist": r.choice(ARTIST), "minutes": r.choice([10, 15, 20, 30, 45, 60])}
        q = "播放%s的歌，播放%d分钟。" % (a["artist"], a["minutes"])
    return "用户请求：" + q + "\n可用工具：book_room(room: integer, date: string, hours: integer)（日期用 YYYY-MM-DD）；translate(text: string, target: string)（目标语言用 ISO 639-1 代码，如 en）；play_music(artist: string, minutes: integer)。", \
        "the tool call as {\"name\": ..., \"arguments\": {...}} using exactly one of the available tools", {"name": kind, "arguments": a}


STRUCT = [S_flight, S_invoice, S_sensor, S_grades, S_tool3]


def struct_derive(t, q):
    """Keys from the prompt text alone (no access to the generator's data)."""
    if t == "S_flight":
        g = re.search(r"航班(\w+?)于2026年(\d+)月(\d+)日(\d\d):(\d\d)从(\S+?)起飞，飞往(\S+?)，旅客座位(\w+)。", q)
        return {"flight": g[1], "date": "2026-%s-%s" % (g[2].zfill(2), g[3].zfill(2)), "departure": g[4] + ":" + g[5], "origin": g[6], "destination": g[7], "seat": g[8]}
    if t == "S_invoice":
        g = re.search(r"：(\S+?)向(\S+?)开具发票，不含税金额(\d+)元，税率(\d+)%，开票日期2026年(\d+)月(\d+)日", q)
        amt, rate = int(g[3]), int(g[4])
        tax = round(amt * rate / 100)
        return {"seller": g[1], "buyer": g[2], "tax_yuan": tax, "total_yuan": amt + tax, "date": "2026-%s-%s" % (g[5].zfill(2), g[6].zfill(2))}
    if t == "S_sensor":
        g = re.search(r"设备(\S+?)上报：温度(-?\d+)度，湿度\d+%，电量(\d+)%。告警规则：温度高于(\d+)度或电量低于(\d+)%时告警", q)
        return {"device": g[1], "temperature": int(g[2]), "battery": int(g[3]), "alarm": int(g[2]) > int(g[4]) or int(g[3]) < int(g[5])}
    if t == "S_grades":
        body = q.split("成绩单：")[1].split("。")[0]
        rows = [(s, int(v)) for s, v in re.findall(r"(%s)(\d+)分" % "|".join(SUBJ), body)]
        name = body[:body.index(rows[0][0])]
        best = max(v for _, v in rows)
        return {"name": name, "total": sum(v for _, v in rows), "best_subject": next(s for s, v in rows if v == best), "passed": all(v >= 60 for _, v in rows)}
    if t == "S_tool3":
        g = re.search(r"预订(\d+)会议室，日期是2026年(\d+)月(\d+)日，使用(\d+)小时", q)
        if g:
            return {"name": "book_room", "arguments": {"room": int(g[1]), "date": "2026-%s-%s" % (g[2].zfill(2), g[3].zfill(2)), "hours": int(g[4])}}
        g = re.search(r"把“(.+?)”翻译成(\S+?)。", q)
        if g:
            return {"name": "translate", "arguments": {"text": g[1], "target": {v: k for k, v in LANG.items()}[g[2]]}}
        g = re.search(r"播放(\S+?)的歌，播放(\d+)分钟", q)
        return {"name": "play_music", "arguments": {"artist": g[1], "minutes": int(g[2])}}
    raise KeyError(t)


# ---- retrieval (new relations, keys parsed back from the text) ------------------------------------------------------

ORG, PLACE = D2.ORG, D2.PLACE
PROJ = ["天枢", "玉衡", "开阳", "摇光", "天璇", "天玑", "北斗", "启明"]
HEAD = "根据下面编号的事实回答问题。\n%s\n\n问题：%s"


def Q_project(r):
    orgs, places, projs = r.sample(ORG, 5), r.sample(PLACE, 5), r.sample(PROJ, 5)
    facts = ["项目%s由%s负责。" % t for t in zip(projs, orgs)] + ["%s的办公地点在%s。" % t for t in zip(orgs, places)]
    r.shuffle(facts)
    k = r.randrange(5)
    need = sorted([facts.index("项目%s由%s负责。" % (projs[k], orgs[k])) + 1, facts.index("%s的办公地点在%s。" % (orgs[k], places[k])) + 1])
    return HEAD % (D2.num(facts), "负责项目%s的团队在哪里办公？" % projs[k]), {"answer": places[k], "cite": need}


def Q_agesum(r):
    ppl = r.sample(NAMES, 5)
    ages = [r.randint(20, 65) for _ in ppl]
    facts = ["%s今年%d岁。" % t for t in zip(ppl, ages)]
    r.shuffle(facts)
    i, j = r.sample(range(5), 2)
    need = sorted(facts.index("%s今年%d岁。" % (ppl[x], ages[x])) + 1 for x in (i, j))
    return HEAD % (D2.num(facts), "%s和%s的年龄加起来一共多少岁？（只写阿拉伯数字）" % (ppl[i], ppl[j])), {"answer": str(ages[i] + ages[j]), "cite": need}


def Q_ext(r):
    orgs, ppl = r.sample(ORG, 4), r.sample(NAMES, 8)
    members, heads, exts = ppl[:4], ppl[4:], r.sample(range(2001, 3000), 4)
    facts = (["%s在%s工作。" % t for t in zip(members, orgs)] + ["%s的负责人是%s。" % t for t in zip(orgs, heads)]
             + ["%s的分机号是%d。" % t for t in zip(heads, exts)])
    r.shuffle(facts)
    k = r.randrange(4)
    need = sorted([facts.index("%s在%s工作。" % (members[k], orgs[k])) + 1, facts.index("%s的负责人是%s。" % (orgs[k], heads[k])) + 1,
                   facts.index("%s的分机号是%d。" % (heads[k], exts[k])) + 1])
    return HEAD % (D2.num(facts), "%s所在团队的负责人的分机号是多少？（只写阿拉伯数字）" % members[k]), {"answer": str(exts[k]), "cite": need}


RETR = [Q_project, Q_agesum, Q_ext]


def retr_derive(t, q):
    body, ques = q.split("\n\n问题：")
    facts = {int(i): f for i, f in re.findall(r"\[(\d+)\] (\S+)", body)}
    proj, office, age, work, head, ext = {}, {}, {}, {}, {}, {}
    pats = ((r"项目(\S+?)由(\S+?)负责。", proj), (r"(\S+?)的办公地点在(\S+?)。", office), (r"(\S+?)今年(\d+)岁。", age),
            (r"(\S+?)在(\S+?)工作。", work), (r"(\S+?)的负责人是(\S+?)。", head), (r"(\S+?)的分机号是(\d+)。", ext))
    for i, f in facts.items():
        for p, d in pats:
            g = re.fullmatch(p, f)
            if g:
                d[g[1]] = (g[2], i)
                break
    ques = ques.strip()
    g = re.fullmatch(r"负责项目(\S+?)的团队在哪里办公？", ques)
    if t == "Q_project" and g:
        o, i0 = proj[g[1]]
        return {"answer": office[o][0], "cite": sorted([i0, office[o][1]])}
    g = re.fullmatch(r"(\S+?)和(\S+?)的年龄加起来一共多少岁？（只写阿拉伯数字）", ques)
    if t == "Q_agesum" and g:
        a, b = age[g[1]], age[g[2]]
        return {"answer": str(int(a[0]) + int(b[0])), "cite": sorted([a[1], b[1]])}
    g = re.fullmatch(r"(\S+?)所在团队的负责人的分机号是多少？（只写阿拉伯数字）", ques)
    if t == "Q_ext" and g:
        o, i0 = work[g[1]]
        h, i1 = head[o]
        e, i2 = ext[h]
        return {"answer": e, "cite": sorted([i0, i1, i2])}
    raise KeyError(t)


# ---- assembly -------------------------------------------------------------------------------------------------------

def v2_code_signatures():
    return {p["sig"] for items in D2.build_all().values() for p in items if p["family"] == "code"}


def build_code(n, banned):
    out, cnt, k = [], {}, 0
    while len(out) < n:
        r = rng("code", k)
        k += 1
        lang = "java" if r.random() < 2 / 3 else "python"
        sig, text, spec = D2.code_problem(r, lang)
        if sig in banned or cnt.get(sig, 0) >= 2:
            continue
        cnt[sig] = cnt.get(sig, 0) + 1
        out.append({"family": "code", "sig": sig, "prompt": text, "answer": spec})
    return out


def simple_family(name, tmpl, n):
    items, seen, k = [], set(), 0
    while len(items) < n:
        f = tmpl[k % len(tmpl)]
        r = rng(name, k)
        k += 1
        if name == "math":
            q, a, chk = f(r)
            assert chk() == int(a), "math check failed %s" % f.__name__
            prompt = q + "\n\nThink step by step if needed. On the last line write exactly: ANSWER: <integer>"
            spec = {"int": int(a), "template": f.__name__}
        elif name == "struct":
            q, keys, ans = f(r)
            prompt = "从下面的信息中提取字段，只输出一个 JSON 对象（不要解释），键为：%s。\n\n%s" % (keys, q)
            assert struct_derive(f.__name__, prompt) == ans, "struct key disagrees with the text: %s %s" % (f.__name__, prompt)
            spec = {"json": ans, "template": f.__name__}
        else:
            q, ans = f(r)
            assert retr_derive(f.__name__, q) == ans, "retrieval key disagrees with the text: %s" % q
            prompt = q + "\n\n" + D2.CITE
            spec = {"answer": ans["answer"], "cite": ans["cite"], "template": f.__name__}
        if prompt in seen:
            continue
        seen.add(prompt)
        items.append({"family": name, "sig": spec["template"], "prompt": prompt, "answer": spec})
    return items


def build_all(banned=None):
    banned = v2_code_signatures() if banned is None else banned
    pools = {"code": build_code(QUOTA["code"], banned), "math": simple_family("math", MATH, QUOTA["math"]),
             "struct": simple_family("struct", STRUCT, QUOTA["struct"]), "retr": simple_family("retr", RETR, QUOTA["retr"])}
    return [dict(it, id="%s-%s-%04d" % (f, SPLIT, j), split=SPLIT) for f in QUOTA for j, it in enumerate(pools[f])]


def digest(data):
    return hashlib.sha256(json.dumps(data, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


# ---- checks ---------------------------------------------------------------------------------------------------------

def selftest():
    v2 = D2.build_all()
    v2all = [p for items in v2.values() for p in items]
    banned = {p["sig"] for p in v2all if p["family"] == "code"}
    data, again = build_all(banned), build_all(banned)
    bad = []
    if digest(data) != digest(again):
        bad.append("not deterministic")
    if len(data) != sum(QUOTA.values()) or any(sum(p["family"] == f for p in data) != q for f, q in QUOTA.items()):
        bad.append("counts")
    if len({p["id"] for p in data}) != len(data) or len({p["prompt"] for p in data}) != len(data):
        bad.append("ids or prompts not unique")
    # disjoint from lpw_data2 (every split) and lpw_data: code signatures, template names, prompts, digit-free skeletons
    if {p["sig"] for p in data if p["family"] == "code"} & banned:
        bad.append("code signature shared with lpw_data2")
    D1 = _mod("lpw_data")
    old_names = {f.__name__.lower() for fs in list(D2.MATH.values()) + list(D2.STRUCT.values()) + list(D2.RETR.values()) for f in fs}
    old_names |= {f.__name__.lower() for f in D1.MATH + D1.STRUCT + D1.RETR}
    if {p["sig"].lower() for p in data if p["family"] != "code"} & old_names:
        bad.append("template name shared with lpw_data / lpw_data2")
    if {p["prompt"] for p in data} & {p["prompt"] for p in v2all}:
        bad.append("prompt shared with lpw_data2")
    skel = lambda ps: {re.sub(r"-?\d+", "#", p["prompt"]) for p in ps if p["family"] != "code"}   # noqa: E731
    if skel(data) & skel(v2all):
        bad.append("prompt skeleton shared with lpw_data2")
    # code: the reference source and the independent interpreter agree on the tests and on 200 random inputs each
    r = rng("agree")
    for p in data:
        if p["family"] != "code":
            continue
        ops = [(o, tuple(q)) for o, q in p["answer"]["ops"]]
        g = {}
        exec(compile(p["answer"]["src"], "ref", "exec"), g)
        if any(g["solve"](list(t["args"])) != t["want"] for t in p["answer"]["tests"]):
            bad.append("key mismatch " + p["id"])
        for _ in range(200):
            a = [r.randint(-20, 20) for _ in range(r.randint(0, 8))]
            if g["solve"](list(a)) != D2.interp(ops, p["answer"]["agg"], a):
                bad.append("implementations disagree " + p["id"])
                break
        if p["answer"]["lang"] == "java":
            for t in p["answer"]["tests"]:
                vals = t["want"] if isinstance(t["want"], list) else [t["want"]]
                if any(not -2 ** 31 <= v < 2 ** 31 for v in vals):
                    bad.append("int range " + p["id"])
    # scorer (lpw_data2.score): gold passes and corrupted answers fail, for math / struct / retrieval (code needs the
    # 4090 sandbox: lpw_data2's javacheck / mutants cover the harness)
    for p in data:
        if p["family"] == "code":
            continue
        t = D2.gold_text(p)
        if not D2.score(p, t):
            bad.append("gold fails " + p["id"])
        if D2.score(p, "") or (p["family"] in ("math", "retr") and D2.score(p, t.replace("ANSWER:", "ANSWR:"))):
            bad.append("corrupted passes " + p["id"])
        if p["family"] == "struct" and D2.score(p, json.dumps({k: (None if i == 0 else v) for i, (k, v) in enumerate(p["answer"]["json"].items())}, ensure_ascii=False)):
            bad.append("struct with a wrong field passes " + p["id"])
    print("problems %d selftest %s hash %s" % (len(data), "PASS" if not bad else "FAIL %s" % bad[:6], digest(data)))
    return 1 if bad else 0


def stats():
    data = build_all()
    by = {}
    for p in data:
        key = p["family"] if p["family"] == "code" else "%s/%s" % (p["family"], p["sig"])
        by[key] = by.get(key, 0) + 1
    code = [p for p in data if p["family"] == "code"]
    print(json.dumps({"total": len(data), "groups": by, "code_signatures": len({p["sig"] for p in code}),
                      "code_java": sum(p["answer"]["lang"] == "java" for p in code), "code_list_answers": sum(p["answer"]["agg"] == "list" for p in code),
                      "struct_alarm_true": sum(1 for p in data if p["sig"] == "S_sensor" and p["answer"]["json"]["alarm"]),
                      "struct_passed_true": sum(1 for p in data if p["sig"] == "S_grades" and p["answer"]["json"]["passed"]),
                      "hash": digest(data)}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "selftest"
    if cmd == "build":
        d = build_all()
        Path(sys.argv[2]).write_text(json.dumps({"split": SPLIT, "sha256": digest(d), "problems": d}, ensure_ascii=False))
        print("wrote %d problems, sha256 %s" % (len(d), digest(d)))
        sys.exit(0)
    if cmd == "hash":
        print(digest(build_all()))
        sys.exit(0)
    sys.exit({"selftest": selftest, "stats": stats}[cmd]())

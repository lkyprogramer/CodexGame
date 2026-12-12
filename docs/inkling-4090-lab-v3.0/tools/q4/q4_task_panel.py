#!/usr/bin/env python3
"""Q4-21 P-G: a small task-level quality panel (H-S vs R0) through the OpenAI-compatible HTTP endpoint.

Usage: q4_task_panel.py <url> <corpus.txt> <arm> <out.jsonl> [--seeds 3] [--max-tokens 4096] | --self-check
Suites (28 items, frozen in this file; the sha256 of the item list goes into every record):
  math-8  integer answers, the last "答案：N" line;      zh-4  Chinese tasks with exact checks;
  code-8  one Python function each, hidden asserts run in a fresh python3 -I subprocess (10 s CPU, 1 GiB, empty temp dir);
  ret-4   a fact inserted at 10 / 40 / 70 / 95 % depth of about 30,000 tokens of corpus text;
  tool-4  three tools: the first response's call (name and arguments), or no call when none is needed.
Tracks: greedy (temperature 0, reasoning_effort off) once; think (effort high, temperature 1.0, top_p 0.95, top_k 20) with
seeds 1..N. Failures, truncations and errors stay in the denominator. --self-check grades reference and wrong answers offline.
"""
import datetime
import hashlib
import http.client
import json
import os
import re
import resource
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request

FENCE = chr(96) * 3
MATH = [
    ("m1", "商店里钢笔 3 支卖 7 元。买 27 支钢笔需要多少元？", 27 // 3 * 7),
    ("m2", "求 1 到 200（含）之间所有能被 3 或 5 整除的整数之和。", sum(i for i in range(1, 201) if i % 3 == 0 or i % 5 == 0)),
    ("m3", "125 的阶乘（125!）末尾有多少个连续的 0？", 31),
    ("m4", "一列火车先用 3 小时行驶 240 千米，又用 2 小时行驶 180 千米。全程的平均速度是每小时多少千米？", 84),
    ("m5", "360 有多少个正因数？", sum(1 for d in range(1, 361) if 360 % d == 0)),
    ("m6", "2 的 20 次方除以 1000 的余数是多少？", 2 ** 20 % 1000),
    ("m7", "一个矩形的周长是 46，面积是 120。它较长的一条边长是多少？", 15),
    ("m8", "一个水池有进水管和出水管。单开进水管 6 小时注满，单开出水管 10 小时放空。空池时两管同时打开，多少小时注满？", 15),
]
MATH_ASK = "\n\n请给出推理，最后单独一行写“答案：<整数>”。"

ZH_SENT = "我的朋友说他的猫是世界上最懒的猫，可是他的狗才是真的懒得出奇的那一只。"
CITIES = ["杭州", "兰州", "大理", "哈尔滨"]
D0 = datetime.date(2026, 12, 12)
WEEK = "一二三四五六日"
ZH = [
    ("z1", "下面这句话里一共有几个“的”字？只回答一个阿拉伯数字。\n" + ZH_SENT, ("int", ZH_SENT.count("的"))),
    ("z2", "去年春天我从杭州出发，先到兰州看黄河，又南下到大理住了一个月，冬天才去哈尔滨看冰灯。"
           "请按出现顺序列出文中所有城市名，用顿号“、”连接，只输出城市名。", ("seq", CITIES)),
    ("z3", "把中文数字“三万零五百零七”写成阿拉伯数字，只输出数字。", ("int", 30507)),
    ("z4", "已知 %d年%d月%d日是星期%s。那么 2027年1月1日是星期几？只回答“星期X”。" % (D0.year, D0.month, D0.day, WEEK[D0.weekday()]),
     ("week", WEEK[datetime.date(2027, 1, 1).weekday()])),
]

CODE = [
    ("c1", "is_palindrome(s: str) -> bool：忽略大小写和所有非字母数字字符后，判断 s 是否回文（空串为 True）。",
     "assert is_palindrome('A man, a plan, a canal: Panama')\nassert not is_palindrome('race a car')\nassert is_palindrome('')\nassert is_palindrome('No 1on!')\nassert not is_palindrome('ab')"),
    ("c2", "merge_intervals(xs: list[list[int]]) -> list[list[int]]：合并重叠或首尾相接的闭区间，按起点升序返回，输入可能无序。",
     "assert merge_intervals([[1,3],[2,6],[8,10],[15,18]]) == [[1,6],[8,10],[15,18]]\nassert merge_intervals([[1,4],[4,5]]) == [[1,5]]\nassert merge_intervals([]) == []\nassert merge_intervals([[5,7],[1,2],[2,3]]) == [[1,3],[5,7]]\nassert merge_intervals([[1,10],[2,3]]) == [[1,10]]"),
    ("c3", "roman_to_int(s: str) -> int：把合法的罗马数字（1 到 3999）转换为整数。",
     "assert roman_to_int('III') == 3\nassert roman_to_int('LVIII') == 58\nassert roman_to_int('MCMXCIV') == 1994\nassert roman_to_int('MMMCMXCIX') == 3999\nassert roman_to_int('XLIV') == 44"),
    ("c4", "lcs_length(a: str, b: str) -> int：返回两个字符串最长公共子序列的长度。",
     "assert lcs_length('abcde', 'ace') == 3\nassert lcs_length('abc', 'def') == 0\nassert lcs_length('', 'x') == 0\nassert lcs_length('AGGTAB', 'GXTXAYB') == 4\nassert lcs_length('a' * 300, 'a' * 200) == 200"),
    ("c5", "top_k_frequent(words: list[str], k: int) -> list[str]：返回出现次数最多的 k 个单词，次数降序，次数相同时按字典序升序。",
     "assert top_k_frequent(['i','love','leetcode','i','love','coding'], 2) == ['i','love']\nassert top_k_frequent(['the','day','is','sunny','the','the','the','sunny','is','is'], 4) == ['the','is','sunny','day']\nassert top_k_frequent(['b','a','c'], 2) == ['a','b']"),
    ("c6", "parse_duration(s: str) -> int：解析形如 '1h30m15s'、'45m'、'2h5s'、'90s' 的时长字符串（各部分可省略但顺序固定为 h、m、s），返回总秒数；格式不合法（包括空串）时抛出 ValueError。",
     "assert parse_duration('1h30m15s') == 5415\nassert parse_duration('45m') == 2700\nassert parse_duration('2h5s') == 7205\nassert parse_duration('90s') == 90\nfor bad in ('', 'abc', '5m1h', '1x'):\n    try:\n        parse_duration(bad)\n    except ValueError:\n        pass\n    else:\n        raise AssertionError(bad)"),
    ("c7", "flatten(x: list) -> list：把任意深度嵌套的列表展开成一维列表，保持顺序；非列表元素（包括字符串和元组）原样保留。",
     "assert flatten([1,[2,[3,[4]],5]]) == [1,2,3,4,5]\nassert flatten([]) == []\nassert flatten([[[]]]) == []\nassert flatten(['ab',[('c',1)]]) == ['ab',('c',1)]\nassert flatten([[1],[[2]],[[[3]]]]) == [1,2,3]"),
    ("c8", "valid_brackets(s: str) -> bool：判断只由 ()[]{} 组成的字符串括号是否匹配且正确嵌套（空串为 True）。",
     "assert valid_brackets('([]{})')\nassert not valid_brackets('(]')\nassert not valid_brackets('([)]')\nassert valid_brackets('')\nassert not valid_brackets('((')\nassert valid_brackets('{[()()]}')"),
]
CODE_ASK = "\n\n用 Python 3 实现上述函数（只用标准库），只输出一个 " + FENCE + "python 代码块，不要写测试或示例调用。"

RET = [("r1", 0.10, "K-3719", "鲁思远", 2846), ("r2", 0.40, "K-5082", "单雨桐", 7135),
       ("r3", 0.70, "K-1264", "闻一舟", 5903), ("r4", 0.95, "K-8847", "车霁明", 3418)]
RET_TOKENS = 30000

TOOLS = [
    {"type": "function", "function": {"name": "get_weather", "description": "Get the weather forecast for a city.",
     "parameters": {"type": "object", "properties": {"city": {"type": "string"}, "day": {"type": "string", "enum": ["today", "tomorrow"]},
                    "unit": {"type": "string", "enum": ["celsius", "fahrenheit"]}}, "required": ["city", "day"]}}},
    {"type": "function", "function": {"name": "convert_currency", "description": "Convert an amount between currencies (ISO 4217 codes).",
     "parameters": {"type": "object", "properties": {"amount": {"type": "number"}, "from": {"type": "string"}, "to": {"type": "string"}},
                    "required": ["amount", "from", "to"]}}},
    {"type": "function", "function": {"name": "search_flights", "description": "Search flights on a date (YYYY-MM-DD).",
     "parameters": {"type": "object", "properties": {"origin": {"type": "string"}, "destination": {"type": "string"}, "date": {"type": "string"}},
                    "required": ["origin", "destination", "date"]}}},
]
TOOL = [
    ("t1", "北京明天天气怎么样？温度用华氏度。", ("get_weather", {"city": {"北京", "beijing"}, "day": {"tomorrow"}, "unit": {"fahrenheit"}})),
    ("t2", "帮我把 250 美元换算成日元。", ("convert_currency", {"amount": {250}, "from": {"usd"}, "to": {"jpy"}})),
    ("t3", "查一下 2027-01-15 从上海飞成都的航班。", ("search_flights", {"origin": {"上海", "shanghai"}, "destination": {"成都", "chengdu"}, "date": {"2027-01-15"}})),
    ("t4", "17 乘以 23 等于多少？直接回答，不需要使用任何工具。", (None, 391)),
]

ITEMS = ([("math-8", i, q + MATH_ASK, a) for i, q, a in MATH] + [("zh-4", i, q, a) for i, q, a in ZH]
         + [("code-8", i, "实现函数 " + q + CODE_ASK, t) for i, q, t in CODE] + [("ret-4", r[0], None, r) for r in RET]
         + [("tool-4", i, q, a) for i, q, a in TOOL])
def canon(x):
    """A process-independent form of an answer (set order follows the string hash seed, so sets are sorted)."""
    if isinstance(x, (set, frozenset)):
        return sorted((canon(v) for v in x), key=repr)
    if isinstance(x, dict):
        return sorted([k, canon(v)] for k, v in x.items())
    if isinstance(x, (list, tuple)):
        return [canon(v) for v in x]
    return x


ITEMS_SHA = hashlib.sha256(json.dumps([[s, i, q, canon(a)] for s, i, q, a in ITEMS], ensure_ascii=False).encode()).hexdigest()


def post_json(url, path, body, timeout=600):
    req = urllib.request.Request(url + path, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(req, timeout=timeout))


def stream(url, body, timeout=1800):
    u = urllib.parse.urlparse(url)
    c = http.client.HTTPConnection(u.hostname, u.port, timeout=timeout)
    t0 = time.monotonic()
    c.request("POST", "/v1/chat/completions", body=json.dumps(dict(body, stream=True, stream_options={"include_usage": True})).encode(),
              headers={"Content-Type": "application/json"})
    r = c.getresponse()
    out = {"status": r.status, "content": "", "reasoning": "", "calls": {}, "finish": None, "usage": None, "error": None}
    if r.status != 200:
        out["error"] = r.read().decode(errors="replace")[:400]
    else:
        for line in iter(r.readline, b""):
            line = line.strip()
            if not line.startswith(b"data: ") or line[6:] == b"[DONE]":
                continue
            ev = json.loads(line[6:])
            if ev.get("error"):
                out["error"] = str(ev["error"])[:400]
            if ev.get("usage"):
                out["usage"] = ev["usage"]
            for ch in ev.get("choices") or []:
                d = ch.get("delta") or {}
                out["content"] += d.get("content") or ""
                out["reasoning"] += d.get("reasoning_content") or ""
                for tc in d.get("tool_calls") or []:
                    k = tc.get("index", len(out["calls"]))
                    e = out["calls"].setdefault(k, {"name": "", "arguments": ""})
                    f = tc.get("function") or {}
                    e["name"] += f.get("name") or ""
                    e["arguments"] += f.get("arguments") or ""
                out["finish"] = ch.get("finish_reason") or out["finish"]
    out["total_ms"] = (time.monotonic() - t0) * 1e3
    c.close()
    out["calls"] = [out["calls"][k] for k in sorted(out["calls"])]
    return out


def last_int(text, tag=None):
    pat = (tag + r"\s*[:：]?\s*\**\s*(-?\d[\d,]*)") if tag else r"(-?\d[\d,]*)"
    m = re.findall(pat, text)
    return int(m[-1].replace(",", "")) if m else None


def limits():
    resource.setrlimit(resource.RLIMIT_AS, (1 << 30, 1 << 30))
    resource.setrlimit(resource.RLIMIT_CPU, (10, 10))
    os.setsid()


def run_code(src, tests):
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "t.py")
        with open(p, "w") as f:
            f.write(src + "\n\n" + tests + "\nprint('ALL_PASS')\n")
        try:
            r = subprocess.run([sys.executable, "-I", "-B", p], cwd=d, capture_output=True, text=True, timeout=15, preexec_fn=limits,
                               env={"PATH": "/usr/bin:/bin"})
        except subprocess.TimeoutExpired:
            return False, "timeout"
        ok = r.returncode == 0 and r.stdout.strip().endswith("ALL_PASS")
        return ok, "" if ok else ((r.stderr.strip().splitlines() or ["rc %d" % r.returncode])[-1])[:200]


def grade(suite, ans, content, calls):
    if suite == "math-8":
        v = last_int(content, "答案")
        return v == ans, "got %s" % v
    if suite == "zh-4":
        kind, want = ans
        t = content.strip()
        if kind == "int":
            v = last_int(t)
            return v == want, "got %s" % v
        if kind == "seq":
            got = re.findall("|".join(CITIES), t)
            return got == want, "got %s" % got
        got = re.findall(r"星期([一二三四五六日天])", t)
        g = got[-1].replace("天", "日") if got else None
        return g == want, "got %s" % g
    if suite == "code-8":
        blocks = re.findall(FENCE + r"(?:python|py)?[ \t]*\n(.*?)" + FENCE, content, re.S)
        if not blocks:
            return False, "no code block"
        return run_code(blocks[-1], ans)
    if suite == "ret-4":
        v = last_int(content.replace(ans[2], ""))
        return v == ans[4], "got %s" % v
    if suite == "tool-4":
        name, want = ans
        if name is None:
            return not calls and last_int(content) == want, "calls %d, got %s" % (len(calls), last_int(content))
        if not calls:
            return False, "no call"
        c = calls[0]
        try:
            a = json.loads(c["arguments"] or "{}")
        except ValueError:
            return False, "arguments not JSON"
        if c["name"] != name:
            return False, "called %s" % c["name"]
        for k, ok in want.items():
            v = a.get(k)
            v = v.strip().lower() if isinstance(v, str) else v
            num = isinstance(v, (int, float)) and not isinstance(v, bool)
            if v not in ok and not (num and any(not isinstance(o, str) and abs(v - o) < 1e-9 for o in ok)):
                return False, "%s=%r" % (k, a.get(k))
        return True, ""
    raise ValueError(suite)


def ret_prompt(url, corpus, item):
    _, depth, key, who, num = item
    fact = "\n（档案备注：仓库编号 %s 的保管员是%s，柜号是 %d。）\n" % (key, who, num)
    ask = "\n\n根据上文，仓库编号 %s 的柜号是多少？只回答柜号数字。" % key

    def make(n):
        body = corpus[:n]
        cut = int(n * depth)
        return [{"role": "user", "content": body[:cut] + fact + body[cut:] + ask}]
    lo, hi = 1000, len(corpus)
    while hi - lo >= 200:
        mid = (lo + hi) // 2
        if post_json(url, "/tokenize", {"messages": make(mid)})["count"] <= RET_TOKENS:
            lo = mid
        else:
            hi = mid
    return make(lo)


def self_check():
    refs = {"math-8": lambda a: "推理……\n答案：%d" % a,
            "zh-4": lambda a: "、".join(a[1]) if a[0] == "seq" else ("星期" + a[1] if a[0] == "week" else str(a[1])),
            "ret-4": lambda a: str(a[4]), "tool-4": lambda a: str(a[1])}
    sols = {
        "c1": "def is_palindrome(s):\n    t=[c.lower() for c in s if c.isalnum()]\n    return t==t[::-1]",
        "c2": "def merge_intervals(xs):\n    out=[]\n    for a,b in sorted(xs):\n        if out and a<=out[-1][1]: out[-1][1]=max(out[-1][1],b)\n        else: out.append([a,b])\n    return out",
        "c3": "def roman_to_int(s):\n    v={'I':1,'V':5,'X':10,'L':50,'C':100,'D':500,'M':1000}\n    return sum(-v[c] if i+1<len(s) and v[c]<v[s[i+1]] else v[c] for i,c in enumerate(s))",
        "c4": "def lcs_length(a,b):\n    p=[0]*(len(b)+1)\n    for x in a:\n        q=[0]\n        for j,y in enumerate(b): q.append(p[j]+1 if x==y else max(p[j+1],q[j]))\n        p=q\n    return p[-1]",
        "c5": "from collections import Counter\ndef top_k_frequent(w,k):\n    c=Counter(w)\n    return sorted(c,key=lambda x:(-c[x],x))[:k]",
        "c6": "import re\ndef parse_duration(s):\n    m=re.fullmatch(r'(?:(\\d+)h)?(?:(\\d+)m)?(?:(\\d+)s)?',s)\n    if not s or not m: raise ValueError(s)\n    h,mi,se=(int(x or 0) for x in m.groups())\n    return h*3600+mi*60+se",
        "c7": "def flatten(x):\n    out=[]\n    for e in x:\n        out.extend(flatten(e) if isinstance(e,list) else [e])\n    return out",
        "c8": "def valid_brackets(s):\n    st=[]\n    for c in s:\n        if c in '([{': st.append(c)\n        elif not st or '([{'[')]}'.index(c)]!=st.pop(): return False\n    return not st",
    }
    bad = []
    for suite, i, q, a in ITEMS:
        if suite == "code-8":
            ok, why = grade(suite, a, "好的：\n" + FENCE + "python\n" + sols[i] + "\n" + FENCE + "\n", [])
            ok = ok and not grade(suite, a, FENCE + "python\ndef x():\n    pass\n" + FENCE, [])[0]
        elif suite == "tool-4" and a[0]:
            args = {k: sorted(v, key=str)[0] for k, v in a[1].items()}
            ok, why = grade(suite, a, "", [{"name": a[0], "arguments": json.dumps(args, ensure_ascii=False)}])
            ok = ok and not grade(suite, a, "", [])[0]
        else:
            ok, why = grade(suite, a, refs[suite](a), [])
            ok = ok and not grade(suite, a, "我不知道", [])[0]
        if not ok:
            bad.append((i, why))
    print(json.dumps({"items": len(ITEMS), "items_sha256": ITEMS_SHA, "bad": bad}, ensure_ascii=False))
    return 1 if bad else 0


def main(argv):
    if "--self-check" in argv:
        return self_check()
    url, corpus_path, arm, outp = argv[:4]
    rest, seeds, maxt = argv[4:], 3, 4096
    while rest:
        if rest[0] == "--seeds" and len(rest) > 1:
            seeds, rest = int(rest[1]), rest[2:]
        elif rest[0] == "--max-tokens" and len(rest) > 1:
            maxt, rest = int(rest[1]), rest[2:]
        else:
            raise SystemExit("unknown " + rest[0])
    corpus = open(corpus_path, encoding="utf-8").read()
    ret = {r[0]: ret_prompt(url, corpus, r) for r in RET}
    n = fails = 0
    with open(outp, "a") as f:
        for track, seed in [("greedy", None)] + [("think", s) for s in range(1, seeds + 1)]:
            for suite, i, q, a in ITEMS:
                msgs = ret[i] if suite == "ret-4" else [{"role": "user", "content": q}]
                body = {"model": "qwen4", "messages": msgs, "max_tokens": maxt, "reasoning_effort": "high" if track == "think" else "off"}
                if suite == "tool-4":
                    body["tools"] = TOOLS
                if track == "think":
                    body.update(temperature=1.0, top_p=0.95, top_k=20, seed=seed)
                else:
                    body.update(temperature=0)
                try:
                    r = stream(url, body)
                except Exception as e:  # noqa: BLE001 - stays in the denominator
                    r = {"status": None, "content": "", "reasoning": "", "calls": [], "finish": None, "usage": None, "error": repr(e)[:300], "total_ms": None}
                if r["error"] or r["status"] != 200:
                    ok, why = False, "error: %s" % r["error"]
                else:
                    ok, why = grade(suite, a, r["content"], r["calls"])
                if ok and r["finish"] == "length":
                    ok, why = False, "length"
                rec = {"arm": arm, "track": track, "seed": seed, "suite": suite, "item": i, "pass": bool(ok), "why": why, "finish": r["finish"],
                       "usage": r["usage"], "total_ms": r["total_ms"], "reasoning_chars": len(r["reasoning"]), "calls": r["calls"],
                       "content": r["content"][:400], "content_sha": hashlib.sha256(r["content"].encode()).hexdigest()[:16], "items_sha256": ITEMS_SHA}
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                f.flush()
                n += 1
                fails += not ok
    print(json.dumps({"arm": arm, "requests": n, "failed": fails, "items_sha256": ITEMS_SHA}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

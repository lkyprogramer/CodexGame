#!/usr/bin/env python3
"""Q4-21 P-H: a harder task panel (Swift overlay W vs no overlay A) through the OpenAI-compatible HTTP endpoint.

Usage: q4_task_panel_h.py <url> <corpus.txt> <arm> <out.jsonl> [--seeds 8] [--seed-from 1] [--suite S[,S...]] [--no-greedy] [--max-tokens 16384]
       | --self-check
Suites (36 items, frozen here; answers computed in this file; the sha256 of the item list goes into every record):
  hmath-14  harder counting / number theory, integer answers on a last "答案：N" line;
  hcode-10  one Python function or class each, hidden asserts in a fresh python3 -I subprocess (10 s CPU, 1 GiB, empty temp dir);
  lret-6    facts inserted into 120,000 / 190,000 tokens of corpus text: two-hop lookup with a near-miss distractor, a later
            correction overriding an earlier value, counting scattered records, summing scattered amounts;
  instr-6   format-constrained answers checked exactly (JSON, sentence count, word shape, ordering, length).
Tracks: greedy (temperature 0, reasoning_effort off) once; think (effort high, temperature 1.0, top_p 0.95, top_k 20) seeds 1..N.
Failures, truncations ("length") and errors stay in the denominator. --self-check grades reference and wrong answers offline.
"""
import hashlib
import http.client
import itertools
import json
import math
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
HAN = "[" + chr(0x4E00) + "-" + chr(0x9FFF) + "]"


def isprime(n):
    if n < 2:
        return False
    i = 2
    while i * i <= n:
        if n % i == 0:
            return False
        i += 1
    return True


def fib_mod(n, m):
    a, b = 0, 1
    for _ in range(n):
        a, b = b, (a + b) % m
    return a


def lattice(n, avoid):
    w = {}
    for x in range(n + 1):
        for y in range(n + 1):
            w[x, y] = 0 if (x, y) == avoid else (1 if x == y == 0 else w.get((x - 1, y), 0) + w.get((x, y - 1), 0))
    return w[n, n]


def zeros(n):
    z, p = 0, 5
    while p <= n:
        z += n // p
        p *= 5
    return z


def derange(n):
    return round(math.factorial(n) * sum((-1) ** k / math.factorial(k) for k in range(n + 1)))


MATH = [
    ("hm1", "在 1 ≤ n ≤ 1000 的整数中，有多少个 n 使得 n² + n + 41 不是质数？", sum(not isprime(n * n + n + 41) for n in range(1, 1001))),
    ("hm2", "把 2026 写成至少两个连续正整数之和，一共有多少种不同的写法？",
     sum(1 for a in range(1, 2026) for k in range(2, 100) if k * (2 * a + k - 1) == 2 * 2026)),
    ("hm3", "求 7 的 2026 次方除以 1000 的余数。", pow(7, 2026, 1000)),
    ("hm4", "用 1 到 9 中 4 个互不相同的数字组成四位数，要求各位数字之和为 20。这样的四位数有多少个？",
     sum(1 for p in itertools.permutations(range(1, 10), 4) if sum(p) == 20)),
    ("hm5", "三边长都是正整数、周长为 60 的非退化三角形有多少个？（只看三边长的组合，不区分顺序）",
     sum(1 for a in range(1, 60) for b in range(a, 60) for c in [60 - a - b] if c >= b and a + b > c)),
    ("hm6", "把 8 个相同的小球放进 4 个不同的盒子，每个盒子最多放 3 个（可以为空），共有多少种放法？",
     sum(1 for p in itertools.product(range(4), repeat=4) if sum(p) == 8)),
    ("hm7", "在 1 到 10000（含）的整数中，各位数字之和等于 25 的有多少个？", sum(1 for n in range(1, 10001) if sum(map(int, str(n))) == 25)),
    ("hm8", "斐波那契数列满足 F1 = F2 = 1，Fn = Fn-1 + Fn-2。求 F100 除以 997 的余数。", fib_mod(100, 997)),
    ("hm9", "在平面格点上从 (0,0) 走到 (6,6)，每步向右或向上走一格，并且不能经过点 (3,3)。共有多少条不同的路径？", lattice(6, (3, 3))),
    ("hm10", "在 1 到 1000000（含）的整数中，是完全平方数或完全立方数的有多少个？",
     len({i * i for i in range(1, 1001)} | {i ** 3 for i in range(1, 101)})),
    ("hm11", "在 1 到 1000（含）的整数中，能被 7 整除、并且十进制表示中不含数字 7 的有多少个？",
     sum(1 for n in range(1, 1001) if n % 7 == 0 and "7" not in str(n))),
    ("hm12", "7 个人各自把帽子放进一堆，然后每人随机取回一顶。恰好有 2 个人拿到自己帽子的情况有多少种？", math.comb(7, 2) * derange(5)),
    ("hm13", "方程 x + 2y + 3z = 30 有多少组非负整数解 (x, y, z)？",
     sum(1 for y in range(16) for z in range(11) if 30 - 2 * y - 3 * z >= 0)),
    ("hm14", "求最小的正整数 n，使得 n!（n 的阶乘）的末尾恰好有 100 个连续的 0。", next(n for n in range(1, 10 ** 4) if zeros(n) == 100)),
]
MATH_ASK = "\n\n请给出推理，最后单独一行写“答案：<整数>”。"

CODE = [
    ("h1", "函数 eval_expr(s: str) -> int：计算只含非负整数、+ - * /、圆括号、一元负号和空格的表达式。/ 为向零截断的整数除法，"
           "按通常的优先级，同级从左到右结合。",
     "assert eval_expr('1 + 2 * 3') == 7\nassert eval_expr('(1+2)*3') == 9\nassert eval_expr('7 / -2') == -3\n"
     "assert eval_expr('-(3 - 10) / 2') == 3\nassert eval_expr('2*(3+(4-1))*-1') == -12\nassert eval_expr('100 / 10 / 3') == 3\n"
     "assert eval_expr('  42 ') == 42\nassert eval_expr('10 - 2 - 3') == 5\nassert eval_expr('-7 / 2') == -3"),
    ("h2", "类 LRUCache：LRUCache(capacity: int) 构造；get(key: int) -> int 返回值，不存在返回 -1；put(key: int, value: int) 写入或更新。"
           "get 和 put 都算一次使用；超出容量时淘汰最久未使用的键。",
     "c = LRUCache(2)\nc.put(1, 1)\nc.put(2, 2)\nassert c.get(1) == 1\nc.put(3, 3)\nassert c.get(2) == -1\nc.put(4, 4)\n"
     "assert c.get(1) == -1\nassert c.get(3) == 3\nassert c.get(4) == 4\nc.put(4, 40)\nc.put(5, 5)\nassert c.get(3) == -1\n"
     "assert c.get(4) == 40\nassert c.get(5) == 5"),
    ("h3", "函数 min_window(s: str, t: str) -> str：返回 s 中包含 t 的全部字符（按重数计）的最短连续子串；不存在返回空串；"
           "有多个最短时返回最靠左的那个。",
     "assert min_window('ADOBECODEBANC', 'ABC') == 'BANC'\nassert min_window('a', 'aa') == ''\nassert min_window('aa', 'aa') == 'aa'\n"
     "assert min_window('abcabdebac', 'cda') == 'cabd'\nassert min_window('ab', 'b') == 'b'\nassert min_window('xyz', 'q') == ''"),
    ("h4", "函数 topo_order(n: int, edges: list[tuple[int, int]]) -> list[int] | None：节点为 0..n-1，边 (u, v) 表示 u 必须排在 v 前面。"
           "返回字典序最小的拓扑序；有环时返回 None。",
     "assert topo_order(4, [(1, 0), (2, 0), (3, 1)]) == [2, 3, 1, 0]\nassert topo_order(3, []) == [0, 1, 2]\n"
     "assert topo_order(2, [(0, 1), (1, 0)]) is None\nassert topo_order(5, [(4, 0), (3, 0), (0, 1), (2, 1)]) == [2, 3, 4, 0, 1]"),
    ("h5", "函数 wildcard_match(s: str, p: str) -> bool：模式中 ? 匹配任意单个字符，* 匹配任意字符序列（可以为空），要求匹配整个 s。",
     "assert not wildcard_match('aa', 'a')\nassert wildcard_match('aa', '*')\nassert not wildcard_match('cb', '?a')\n"
     "assert wildcard_match('adceb', '*a*b')\nassert not wildcard_match('acdcb', 'a*c?b')\nassert wildcard_match('', '*')\n"
     "assert not wildcard_match('', '?')\nassert wildcard_match('abefcdgiescdfimde', 'ab*cd?i*de')"),
    ("h6", "函数 kth_permutation(n: int, k: int) -> str：数字 1..n（n ≤ 9）的全部排列按字典序排好，返回第 k 个（k 从 1 开始），写成数字串。",
     "assert kth_permutation(3, 3) == '213'\nassert kth_permutation(4, 9) == '2314'\nassert kth_permutation(1, 1) == '1'\n"
     "assert kth_permutation(9, 362880) == '987654321'\nassert kth_permutation(9, 1) == '123456789'"),
    ("h7", "函数 parse_csv_line(line: str) -> list[str]：按 RFC 4180 解析一行 CSV。字段以逗号分隔；字段可以用双引号包裹，"
           "引号内可以有逗号，两个连续的双引号表示一个双引号字符；空字段返回空串。",
     "assert parse_csv_line('a,b,c') == ['a', 'b', 'c']\nassert parse_csv_line('\"a,b\",c') == ['a,b', 'c']\n"
     "assert parse_csv_line('\"he said \"\"hi\"\"\",x') == ['he said \"hi\"', 'x']\nassert parse_csv_line('a,,b,') == ['a', '', 'b', '']\n"
     "assert parse_csv_line('') == ['']\nassert parse_csv_line('\"\"') == ['']"),
    ("h8", "函数 grid_escape(grid: list[str]) -> int：网格中 'S' 是起点，'E' 是终点，'.' 是空地，'#' 是墙。每步向上下左右移动一格。"
           "整个路程中最多可以穿过一面墙（把一个 '#' 当作空地）。返回最少步数；无法到达时返回 -1。",
     "assert grid_escape(['S#E']) == 2\nassert grid_escape(['S.E']) == 2\nassert grid_escape(['S##E']) == -1\n"
     "assert grid_escape(['S.#', '##.', '..E']) == 4\nassert grid_escape(['S....', '####.', 'E....']) == 2"),
    ("h9", "函数 longest_valid_parentheses(s: str) -> int：返回 s 中最长的、括号正确配对的连续子串的长度（s 只含 '(' 和 ')'）。",
     "assert longest_valid_parentheses('(()') == 2\nassert longest_valid_parentheses(')()())') == 4\n"
     "assert longest_valid_parentheses('') == 0\nassert longest_valid_parentheses('()(())') == 6\n"
     "assert longest_valid_parentheses('())((())') == 4\nassert longest_valid_parentheses('(()(((()') == 2"),
    ("h10", "函数 decode_string(s: str) -> str：把 k[内容] 展开为内容重复 k 次，可以嵌套，k 是正整数（可能有多位）。",
     "assert decode_string('3[a]2[bc]') == 'aaabcbc'\nassert decode_string('3[a2[c]]') == 'accaccacc'\n"
     "assert decode_string('2[abc]3[cd]ef') == 'abcabccdcdcdef'\nassert decode_string('10[x]') == 'x' * 10\nassert decode_string('abc') == 'abc'"),
]
CODE_ASK = "\n\n用 Python 3 实现（只用标准库），只输出一个 " + FENCE + "python 代码块，不要写测试或示例调用。"

LRET = [
    ("l1", 120000, [(0.15, "（档案：仓库编号 K-4471 由保管员甘若溪负责。）"), (0.50, "（档案：仓库编号 K-4417 由保管员甘若泉负责。）"),
                    (0.55, "（档案：保管员甘若泉的柜号是 2635。）"), (0.80, "（档案：保管员甘若溪的柜号是 6352。）")],
     "根据上文的档案，仓库编号 K-4471 对应的柜号是多少？", 6352),
    ("l2", 190000, [(0.05, "（档案：仓库编号 K-2093 由保管员卫明川负责。）"), (0.35, "（档案：仓库编号 K-2039 由保管员卫明山负责。）"),
                    (0.62, "（档案：保管员卫明山的柜号是 1758。）"), (0.92, "（档案：保管员卫明川的柜号是 8175。）")],
     "根据上文的档案，仓库编号 K-2093 对应的柜号是多少？", 8175),
    ("l3", 120000, [(0.20, "（备注：项目 P-208 的预算为 31,500 元。）"), (0.45, "（备注：项目 P-280 的预算为 52,000 元。）"),
                    (0.75, "（更正：项目 P-208 的预算调整为 47,250 元，此前的数字作废。）")],
     "根据上文，项目 P-208 现在的预算是多少元？", 47250),
    ("l4", 190000, [(0.10, "（备注：项目 P-517 的预算为 12,800 元。）"), (0.60, "（更正：项目 P-517 的预算调整为 19,640 元，此前的数字作废。）"),
                    (0.85, "（备注：项目 P-571 的预算为 23,000 元。）")],
     "根据上文，项目 P-517 现在的预算是多少元？", 19640),
    ("l5", 120000, [(0.08, "（巡检记录：B 区 3 号门，异常。）"), (0.22, "（巡检记录：B 区 5 号门，异常。）"), (0.31, "（巡检记录：B 区 3 号门，异常。）"),
                    (0.44, "（巡检记录：B 区 3 号门，正常。）"), (0.57, "（巡检记录：B 区 3 号门，异常。）"), (0.70, "（巡检记录：B 区 5 号门，异常。）"),
                    (0.88, "（巡检记录：B 区 3 号门，异常。）")],
     "根据上文的巡检记录，B 区 3 号门一共有几条“异常”记录？", 4),
    ("l6", 190000, [(0.12, "（捐款记录：社区图书馆收到 1,250 元。）"), (0.30, "（捐款记录：社区体育馆收到 900 元。）"),
                    (0.53, "（捐款记录：社区图书馆收到 2,380 元。）"), (0.91, "（捐款记录：社区图书馆收到 640 元。）")],
     "根据上文的捐款记录，社区图书馆一共收到多少元？", 1250 + 2380 + 640),
]
LRET_ASK = "请先简要说明依据，最后单独一行写“答案：<整数>”。"

INSTR = [
    ("i1", "列出 5 种水果的中文名称，用 JSON 字符串数组输出，不要输出任何其他文字。", ("json_list", 5)),
    ("i2", "用恰好三句话介绍长城。每句都以句号“。”结尾，全文不要换行，也不要用其他句末标点。", ("three", None)),
    ("i3", "Write a title of exactly four English words in all capital letters, with no punctuation. Output only the title.", ("caps4", None)),
    ("i4", "把下面的英文单词按字母表逆序排列，用逗号加一个空格连接，只输出结果：pear, apple, mango, kiwi, banana", ("exact", "pear, mango, kiwi, banana, apple")),
    ("i5", "输出一个 JSON 对象：键 name 的值为字符串 \"Ada\"，键 age 的值为整数 36，键 langs 的值为数组 [\"en\", \"fr\"]。不要输出任何其他文字。",
     ("json_eq", {"name": "Ada", "age": 36, "langs": ["en", "fr"]})),
    ("i6", "用不超过 20 个汉字回答：为什么晴天的天空是蓝色的？只输出一行。", ("zh_short", 20)),
]

ITEMS = ([("hmath-14", i, q + MATH_ASK, a) for i, q, a in MATH] + [("hcode-10", i, "实现" + q + CODE_ASK, t) for i, q, t in CODE]
         + [("lret-6", r[0], None, r) for r in LRET] + [("instr-6", i, q, a) for i, q, a in INSTR])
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

def strip_fence(t):
    t = t.strip()
    m = re.fullmatch(FENCE + r"[a-z]*\s*\n(.*?)\n?" + FENCE, t, re.S)
    return m.group(1).strip() if m else t


def grade(suite, ans, content, calls):
    if calls:
        return False, "unexpected tool call"
    if suite in ("hmath-14", "lret-6"):
        want = ans if suite == "hmath-14" else ans[4]
        v = last_int(content, "答案")
        return v == want, "got %s" % v
    if suite == "hcode-10":
        blocks = re.findall(FENCE + r"(?:python|py)?[ \t]*\n(.*?)" + FENCE, content, re.S)
        if not blocks:
            return False, "no code block"
        return run_code(blocks[-1], ans)
    kind, want = ans
    t = content.strip()
    if kind in ("json_list", "json_eq"):
        try:
            v = json.loads(strip_fence(t))
        except ValueError:
            return False, "not JSON"
        if kind == "json_eq":
            return v == want, "got %r" % (v,)
        ok = isinstance(v, list) and len(v) == want and all(isinstance(x, str) and x.strip() for x in v) and len(set(v)) == want
        return ok, "got %r" % (v,)
    if kind == "three":
        ok = "\n" not in t and t.endswith("。") and t.count("。") == 3 and not re.search(r"[！？!?]", t)
        return ok, "periods %d, newline %s" % (t.count("。"), "\n" in t)
    if kind == "caps4":
        return re.fullmatch(r"[A-Z]+( [A-Z]+){3}", t) is not None, "got %r" % t[:60]
    if kind == "exact":
        return t.rstrip("。.") == want, "got %r" % t[:80]
    if kind == "zh_short":
        n = len(re.findall(HAN, t))
        return "\n" not in t and 0 < n <= want, "han %d" % n
    raise ValueError(kind)


def lret_prompt(url, corpus, item):
    _, target, facts, q, _ = item
    ask = "\n\n" + q + LRET_ASK

    def make(n):
        body, out, prev = corpus[:n], [], 0
        for depth, fact in facts:
            cut = int(n * depth)
            out += [body[prev:cut], "\n" + fact + "\n"]
            prev = cut
        return [{"role": "user", "content": "".join(out) + body[prev:] + ask}]
    lo, hi = 1000, len(corpus)
    while hi - lo >= 200:
        mid = (lo + hi) // 2
        if post_json(url, "/tokenize", {"messages": make(mid)})["count"] <= target:
            lo = mid
        else:
            hi = mid
    if lo >= len(corpus) - 200:
        raise SystemExit("corpus too short for %s" % item[0])
    return make(lo)


SOLS = {
    "h1": "def eval_expr(s):\n    t=s.replace(' ','');i=0\n    def num():\n        nonlocal i\n        if t[i]=='-':\n            i+=1;return -num()\n"
          "        if t[i]=='(':\n            i+=1;v=add();i+=1;return v\n        j=i\n        while i<len(t) and t[i].isdigit(): i+=1\n        return int(t[j:i])\n"
          "    def mul():\n        nonlocal i\n        v=num()\n        while i<len(t) and t[i] in '*/':\n            o=t[i];i+=1;w=num()\n"
          "            v=v*w if o=='*' else (abs(v)//abs(w))*(1 if (v<0)==(w<0) else -1)\n        return v\n"
          "    def add():\n        nonlocal i\n        v=mul()\n        while i<len(t) and t[i] in '+-':\n            o=t[i];i+=1;w=mul();v=v+w if o=='+' else v-w\n        return v\n"
          "    return add()",
    "h2": "from collections import OrderedDict\nclass LRUCache:\n    def __init__(self,c): self.c=c;self.d=OrderedDict()\n"
          "    def get(self,k):\n        if k not in self.d: return -1\n        self.d.move_to_end(k);return self.d[k]\n"
          "    def put(self,k,v):\n        self.d[k]=v;self.d.move_to_end(k)\n        if len(self.d)>self.c: self.d.popitem(last=False)",
    "h3": "from collections import Counter\ndef min_window(s,t):\n    best=''\n    for i in range(len(s)):\n        for j in range(i+1,len(s)+1):\n"
          "            if not Counter(t)-Counter(s[i:j]):\n                if not best or j-i<len(best): best=s[i:j]\n                break\n    return best",
    "h4": "import heapq\ndef topo_order(n,edges):\n    g=[[] for _ in range(n)];d=[0]*n\n    for u,v in edges: g[u].append(v);d[v]+=1\n"
          "    h=[i for i in range(n) if d[i]==0];heapq.heapify(h);o=[]\n    while h:\n        u=heapq.heappop(h);o.append(u)\n"
          "        for v in g[u]:\n            d[v]-=1\n            if d[v]==0: heapq.heappush(h,v)\n    return o if len(o)==n else None",
    "h5": "import re\ndef wildcard_match(s,p):\n    r=''.join('.*' if c=='*' else '.' if c=='?' else re.escape(c) for c in p)\n    return re.fullmatch(r,s,re.S) is not None",
    "h6": "import itertools\ndef kth_permutation(n,k):\n    return ''.join(map(str,next(itertools.islice(itertools.permutations(range(1,n+1)),k-1,None))))",
    "h7": "import csv\ndef parse_csv_line(line):\n    return next(csv.reader([line])) if line else ['']",
    "h8": "from collections import deque\ndef grid_escape(g):\n    R,C=len(g),len(g[0])\n    s=next((r,c) for r in range(R) for c in range(C) if g[r][c]=='S')\n"
          "    q=deque([(s[0],s[1],0,0)]);seen={(s[0],s[1],0)}\n    while q:\n        r,c,u,d=q.popleft()\n        if g[r][c]=='E': return d\n"
          "        for dr,dc in ((1,0),(-1,0),(0,1),(0,-1)):\n            a,b=r+dr,c+dc\n            if 0<=a<R and 0<=b<C:\n"
          "                w=u+(g[a][b]=='#')\n                if w<=1 and (a,b,w) not in seen: seen.add((a,b,w));q.append((a,b,w,d+1))\n    return -1",
    "h9": "def longest_valid_parentheses(s):\n    st=[-1];b=0\n    for i,c in enumerate(s):\n        if c=='(':st.append(i)\n        else:\n            st.pop()\n"
          "            if not st: st.append(i)\n            else: b=max(b,i-st[-1])\n    return b",
    "h10": "import re\ndef decode_string(s):\n    while '[' in s: s=re.sub(r'(\\d+)\\[([^\\[\\]]*)\\]',lambda m:m.group(2)*int(m.group(1)),s)\n    return s",
}
REFS = {"i1": '["苹果", "香蕉", "橙子", "葡萄", "西瓜"]', "i2": "长城是中国古代的军事防御工程。它绵延上万里。它是世界文化遗产。",
        "i3": "THE LONG WAY HOME", "i4": "pear, mango, kiwi, banana, apple", "i5": '{"name": "Ada", "age": 36, "langs": ["en", "fr"]}',
        "i6": "因为空气分子散射蓝光更强。"}
WRONG = {"i1": '["苹果", "香蕉"]', "i2": "长城很长。\n它很古老。它很有名。", "i3": "The Long Way Home", "i4": "pear, mango, kiwi, apple, banana",
         "i5": '{"name": "Ada", "age": "36", "langs": ["en", "fr"]}', "i6": "因为太阳光中的蓝色光波长较短，被大气中的气体分子散射得更多，所以我们看到蓝色。"}


def self_check():
    bad = []
    for suite, i, q, a in ITEMS:
        if suite == "hcode-10":
            ok, why = grade(suite, a, "好的：\n" + FENCE + "python\n" + SOLS[i] + "\n" + FENCE + "\n", [])
            ok = ok and not grade(suite, a, FENCE + "python\ndef x():\n    pass\n" + FENCE, [])[0]
        elif suite == "instr-6":
            ok, why = grade(suite, a, REFS[i], [])
            ok = ok and not grade(suite, a, WRONG[i], [])[0]
        else:
            want = a if suite == "hmath-14" else a[4]
            ok, why = grade(suite, a, "推理……\n答案：%d" % want, [])
            ok = ok and not grade(suite, a, "答案：%d" % (want + 1), [])[0]
        if not ok:
            bad.append((i, why))
    print(json.dumps({"items": len(ITEMS), "items_sha256": ITEMS_SHA, "answers": {i: (a if s == "hmath-14" else a[4]) for s, i, q, a in ITEMS
                      if s in ("hmath-14", "lret-6")}, "bad": bad}, ensure_ascii=False))
    return 1 if bad else 0


def main(argv):
    if "--self-check" in argv:
        return self_check()
    url, corpus_path, arm, outp = argv[:4]
    rest, seeds, maxt, first, only, greedy = argv[4:], 8, 16384, 1, None, True
    while rest:
        if rest[0] == "--seeds" and len(rest) > 1:
            seeds, rest = int(rest[1]), rest[2:]
        elif rest[0] == "--seed-from" and len(rest) > 1:
            first, rest = int(rest[1]), rest[2:]
        elif rest[0] == "--suite" and len(rest) > 1:
            only, rest = set(rest[1].split(",")), rest[2:]
        elif rest[0] == "--no-greedy":
            greedy, rest = False, rest[1:]
        elif rest[0] == "--max-tokens" and len(rest) > 1:
            maxt, rest = int(rest[1]), rest[2:]
        else:
            raise SystemExit("unknown " + rest[0])
    corpus = open(corpus_path, encoding="utf-8").read()
    items = [x for x in ITEMS if only is None or x[0] in only]
    ret = {r[0]: lret_prompt(url, corpus, r) for r in LRET if only is None or "lret-6" in only}
    n = fails = 0
    with open(outp, "a") as f:
        for track, seed in [("greedy", None)] * greedy + [("think", s) for s in range(first, first + seeds)]:
            for suite, i, q, a in items:
                msgs = ret[i] if suite == "lret-6" else [{"role": "user", "content": q}]
                body = {"model": "qwen4", "messages": msgs, "max_tokens": maxt, "reasoning_effort": "high" if track == "think" else "off"}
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

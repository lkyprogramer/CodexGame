"""Tool-call parameter ambiguity scan (aggregates only, no text printed): decodes each request's output tokens and counts the
tool calls whose body holds more "\n</parameter>" closes than line-start "<parameter=" opens (a value with a literal close tag:
the first-close rule of parse_call and qwen4_detector.py cuts it), and the calls whose first-close parse leaves non-blank text
unparsed between parameters.
usage: python3 -IB pa_toolscan.py <tokenizer.json> <requests.jsonl> [...]"""
import json, re, sys

tj = json.load(open(sys.argv[1]))
bs = list(range(ord("!"), ord("~") + 1)) + list(range(0xA1, 0xAD)) + list(range(0xAE, 0x100))
cs = bs[:]
n = 0
for b in range(256):
    if b not in bs:
        bs.append(b); cs.append(256 + n); n += 1
u2b = {chr(c): b for b, c in zip(bs, cs)}
id2 = {}
for t, i in tj["model"]["vocab"].items():
    id2[i] = ("b", t)
for a in tj.get("added_tokens", []):
    id2[a["id"]] = ("s", a["content"])

def decode(ids):
    out, buf = [], bytearray()
    for i in ids:
        k, t = id2.get(i, ("s", ""))
        if k == "s":
            out.append(buf.decode("utf-8", "replace")); buf = bytearray(); out.append(t)
        else:
            buf.extend(u2b.get(ch, 0) for ch in t)
    out.append(buf.decode("utf-8", "replace"))
    return "".join(out)

CALL = re.compile(r"<tool_call>\r?\n<function=(?P<name>[^>]*)>\r?\n(?P<body>.*?)</function>\r?\n</tool_call>", re.S)
for path in sys.argv[2:]:
    reqs = calls = amb = orphan = lit = 0
    for l in open(path):
        try:
            x = json.loads(l)
        except ValueError:
            continue
        d = x.get("data") or {}
        if x.get("event") != "request_end" or not d.get("tokens"):
            continue
        reqs += 1
        text = decode(d["tokens"])
        for m in CALL.finditer(text):
            calls += 1
            body = m.group("body").replace("\r\n", "\n")
            opens = len(re.findall(r"(?:^|\n)<parameter=", body))
            closes = body.count("\n</parameter>")
            amb += closes > opens
            lit += "</parameter>" in re.sub(r"\n</parameter>", "", body)
            at, bad = 0, False
            while True:
                s = body.find("<parameter=", at)
                gap = body[at:s if s >= 0 else len(body)]
                if gap.strip():
                    bad = True
                if s < 0:
                    break
                c = body.find("\n</parameter>", s)
                if c < 0:
                    break
                at = c + len("\n</parameter>")
            orphan += bad
    print("%s: requests %d, tool calls %d, more closes than opens %d, unparsed text between parameters %d, other literal </parameter> %d" % (
        re.sub(r"^/home/[^/]+/(inkling-lab-v3/)?", "~/", path), reqs, calls, amb, orphan, lit))

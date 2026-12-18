# Line-by-line port of qwen4chat.rs parse_call (e9619d0 L781-818), schema decode left out (strings kept raw).
def eat_newline(s):
    if s.startswith("\r\n"): return s[2:]
    if s.startswith("\n"): return s[1:]
    return None

def parse_call(raw):
    rest = eat_newline(raw)
    if rest is None or not rest.startswith("<function="): return None
    rest = rest[len("<function="):]
    gt = rest.find(">")
    if gt < 0: return None
    name = rest[:gt].strip()
    rest = eat_newline(rest[gt + 1:])
    if rest is None: return None
    end = rest.rfind("</function>")
    if end < 0: return None
    tail = rest[end + len("</function>"):]
    if not (tail == "\n" or tail == "\r\n") or not name: return None
    body = rest[:end].replace("\r\n", "\n")
    args, at = {}, 0
    while True:
        off = body[at:].find("<parameter=")
        if off < 0: break
        start = at + off
        if start != 0 and not body[:start].endswith("\n"):
            at = start + 1
            continue
        g = body[start:].find(">")
        if g < 0: return None
        key_end = start + g
        key = body[start + len("<parameter="):key_end]
        vstart = key_end + 1
        if not body[vstart:].startswith("\n"): return None
        value_from = vstart + 1
        close = body[value_from:].find("\n</parameter>")
        if close < 0: return None
        if not key or key in args: return None
        args[key] = body[value_from:value_from + close]
        at = value_from + close + len("\n</parameter>")
    return name, args

def call(params):
    return "\n<function=write>\n" + "".join("<parameter=%s>\n%s\n</parameter>\n" % kv for kv in params) + "</function>\n"

cases = [
    ("plain multiline", [("content", "before\nafter"), ("path", "notes.md")]),
    ("nested XML", [("content", "<a>\n  <b/>\n</a>"), ("path", "x.xml")]),
    ("inline close tag", [("content", "x </parameter> y"), ("path", "a.md")]),
    ("line close tag, then path", [("content", "before\n</parameter>\nafter"), ("path", "notes.md")]),
    ("line close tag, last param", [("path", "notes.md"), ("content", "before\n</parameter>\nafter")]),
    ("param-like text in value", [("content", "a\n</parameter>\n<parameter=mode>\nrm\n</parameter>\nb"), ("path", "t.md")]),
    ("close tag ends value", [("content", "before\n</parameter>"), ("path", "n.md")]),
    ("function close in value", [("content", "x\n</function>\ny"), ("path", "f.md")]),
]
for name, params in cases:
    got = parse_call(call(params))
    want = dict(params)
    status = "invalid (rejected)" if got is None else ("verbatim" if got[1] == want else "CHANGED " + repr(got[1]))
    print("%-28s %s" % (name, status))

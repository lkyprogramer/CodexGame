"""v3.0.456: the parse_call of fork 0e7e070 (Responses) against the one before (009a130) on real tool calls, aggregates only (no
text printed). Each request_end's output is decoded; each <tool_call>..</tool_call> body is parsed by both rules, with the
tool schemas read from the request's own prompt (its <tools> block) when the log holds the prompt, and the outcomes counted.
usage: python3 -IB rs_callscan.py <tokenizer.json> <requests.jsonl> [...]"""
import collections, json, re, sys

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


def eat_newline(s):
    if s.startswith("\r\n"):
        return s[2:]
    if s.startswith("\n"):
        return s[1:]
    return None


def head(raw):
    rest = eat_newline(raw)
    if rest is None or not rest.startswith("<function="):
        return None
    rest = rest[len("<function="):]
    gt = rest.find(">")
    if gt < 0:
        return None
    name = rest[:gt].strip()
    rest = eat_newline(rest[gt + 1:])
    if rest is None:
        return None
    end = rest.rfind("</function>")
    if end < 0:
        return None
    tail = rest[end + len("</function>"):]
    if not (tail == "\n" or tail == "\r\n") or not name:
        return None
    return name, rest[:end]


def old_parse(raw):  # parse_call of 009a130 (parse_call_port.py)
    h = head(raw)
    if h is None:
        return None
    name, body = h[0], h[1].replace("\r\n", "\n")
    args, at = {}, 0
    while True:
        off = body[at:].find("<parameter=")
        if off < 0:
            break
        start = at + off
        if start != 0 and not body[:start].endswith("\n"):
            at = start + 1
            continue
        g = body[start:].find(">")
        if g < 0:
            return None
        key = body[start + len("<parameter="):start + g]
        if not body[start + g + 1:].startswith("\n"):
            return None
        vf = start + g + 2
        close = body[vf:].find("\n</parameter>")
        if close < 0 or not key or key in args:
            return None
        args[key] = body[vf:vf + close]
        at = vf + close + len("\n</parameter>")
    return name, args


WS = " \t\n\r\x0c"
CLOSE = "\n</parameter>"


def opens(s):
    if not s.startswith("<parameter="):
        return None
    a = s[len("<parameter="):]
    g = a.find(">")
    return a[:g] if g >= 0 else None


def new_parse(raw, props):  # parse_call of 0e7e070; (result, why rejected)
    h = head(raw)
    if h is None:
        return None, "head"
    name, body = h
    declared = lambda k: props is None or k in props
    args, rest = {}, body.lstrip(WS)
    while rest:
        key = opens(rest)
        if key is None:
            return None, "text between blocks"
        if not key or "\n" in key:
            return None, "bad key"
        if not declared(key):
            return None, "undeclared key"
        if key in args:
            return None, "repeated key"
        value = rest[len("<parameter=") + len(key) + 1:]
        if not value.startswith("\n"):
            return None, "no newline after key"
        value, frm = value[1:], 0
        while True:
            off = value.find(CLOSE, frm)
            if off < 0:
                return None, "unclosed value"
            nxt = value[off + len(CLOSE):].lstrip(WS)
            k = opens(nxt)
            if not nxt or (k is not None and declared(k)):
                v = value[:off]
                break
            if k is not None:
                return None, "close then undeclared block"
            frm = off + 1
        if any(l.startswith("<parameter=") and l.endswith(">") and declared(l[len("<parameter="):-1]) for l in v.split("\n")):
            return None, "declared opener inside a value"
        args[key] = v
        rest = nxt
    return (name, args), None


def schemas(prompt_ids):
    for n_ in (40000, len(prompt_ids)):
        text = decode(prompt_ids[:n_])
        a = text.find("<tools>\n")
        b = text.find("</tools>", a)
        if a >= 0 and b >= 0:
            out = {}
            for line in text[a + 8:b].splitlines():
                if line.strip():
                    t = json.loads(line)
                    f = t.get("function", t)
                    p = (f.get("parameters") or {}).get("properties")
                    out[f.get("name")] = p if isinstance(p, dict) else None
            return out
    return {}


CALL = re.compile(r"<tool_call>(.*?)</tool_call>", re.S)
for path in sys.argv[2:]:
    c = collections.Counter()
    for l in open(path):
        try:
            x = json.loads(l)
        except ValueError:
            continue
        d = x.get("data") or {}
        if x.get("event") != "request_end" or not d.get("tokens"):
            continue
        c["requests"] += 1
        text = decode(d["tokens"])
        calls = list(CALL.finditer(text))
        if not calls:
            continue
        sch = schemas(d["prompt"]) if d.get("prompt") else None
        c["requests with a prompt" if sch is not None else "requests without a prompt"] += 1
        think_end = text.find("</think>")
        for m in calls:
            c["tool calls"] += 1
            raw = m.group(1)
            if think_end < 0 or m.start() < think_end:
                c["calls inside reasoning"] += 1
            if "\r" in raw:
                c["calls with CR"] += 1
            name = (re.match(r"\r?\n<function=([^>]*)>", raw) or [None, None])[1]
            props = None if sch is None else sch.get(name.strip() if name else name)
            if sch is not None and props is None:
                c["calls whose tool has no schema in the prompt"] += 1
            o = old_parse(raw)
            nw, why = new_parse(raw, props)
            if o is None and nw is None:
                c["both invalid"] += 1
            elif o is None:
                c["009a130 invalid, 0e7e070 valid"] += 1
            elif nw is None:
                c["009a130 valid, 0e7e070 invalid: " + why] += 1
            elif o == nw:
                c["same arguments"] += 1
            else:
                same_lf = o == (nw[0], {k: v.replace("\r\n", "\n") for k, v in nw[1].items()})
                c["values differ only by CRLF" if same_lf else "different arguments"] += 1
        c["unclosed calls (cut)"] += text.count("<tool_call>") - len(calls)
    print("%s: %s" % (re.sub(r"^/home/[^/]+/(inkling-lab-v3/)?", "~/", path), json.dumps(dict(sorted(c.items())), ensure_ascii=False)))

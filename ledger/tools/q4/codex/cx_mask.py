#!/usr/bin/env python3
"""Takes one project's Codex sessions and masks what is private in them. Runs on the owner's machine only; prints counts, never text.

usage: cx_mask.py --project <directory name> --out <dir> --model <dir> [--known <file>] [--sessions 40] [--million 12] [--betterleaks <path>]
--model: openai/privacy-filter, the q4 ONNX files (README.md); "none" leaves that layer out, and the result then says so.
--million: takes no further session once the different texts are this many million characters; the model reads each of them.
--known: a text file, one private value a line (keys, inner host names, people, customers): each is replaced wherever it appears.

Kept of a session: messages, tool calls, tool outputs, their order and relative times. Left out: reasoning, compactions, images, events.
Layers: 1 known values (the file, this machine's user, host, ssh and git names, the authors in the project's git history); 2 patterns; 3 Betterleaks, without its online checks: a tool output
with a finding of medium or high confidence goes as a whole; 4 openai/privacy-filter. A value found anywhere is replaced everywhere; one that is a
plain word or very short only in the text it was found in, so that code stays readable. The same value always gets the same substitute. At the end every value found is searched for in the result, and Betterleaks runs over it: a text with anything left is taken out.
This lowers the risk; it does not make the text anonymous, and it does not hide the source code. The model misses
most Chinese names in running text (measured 2026-12-29): --known has to hold them. Read review.txt before the file goes anywhere.
"""
import argparse, collections, getpass, glob, hashlib, ipaddress, json, os, random, re, shutil, socket, subprocess, sys, tempfile, time

A = argparse.ArgumentParser()
A.add_argument("--project", required=True), A.add_argument("--out", required=True), A.add_argument("--known"), A.add_argument("--sessions", type=int, default=40)
A.add_argument("--model", required=True), A.add_argument("--million", type=float, default=12), A.add_argument("--betterleaks", default="betterleaks"), A.add_argument("--root", default="~/.codex")
a = A.parse_args()
os.umask(0o077)
out = os.path.abspath(os.path.expanduser(a.out))
os.makedirs(out, exist_ok=True)
for f in ("sessions.jsonl", "review.txt"):
    if os.path.exists(f"{out}/{f}"):
        sys.exit(f"{out}/{f} exists")
if not shutil.which(a.betterleaks):
    sys.exit("betterleaks not found: brew install betterleaks")
C, rnd = collections.Counter(), random.Random(20261229)
FILES = {
    "tokenizer.json": "0614fe83cadab421296e664e1f48f4261fa8fef6e03e63bb75c20f38e37d07d3",
    "onnx/model_q4.onnx": "8f7dee8b46d096f052b359375dfba5d983cc4d18c44a783bf548615c472f8dea",
    "onnx/model_q4.onnx_data": "f30998e28c71c5374cc7e8b7de8f0f83e981592c0c2d652d2ad4928454dbb496",
}
if a.model != "none":
    import numpy as np, onnxruntime
    from tokenizers import Tokenizer

    a.model = os.path.expanduser(a.model)
    for f, want in FILES.items():
        d = hashlib.sha256()
        with open(f"{a.model}/{f}", "rb") as h:
            while b := h.read(1 << 24):
                d.update(b)
        if d.hexdigest() != want:
            sys.exit(f"{f}: not the expected file")
    LABEL = [x.split("-", 1)[-1] for _, x in sorted(json.load(open(a.model + "/config.json"))["id2label"].items(), key=lambda x: int(x[0]))]
    tok, net = Tokenizer.from_file(a.model + "/tokenizer.json"), onnxruntime.InferenceSession(a.model + "/onnx/model_q4.onnx", providers=["CPUExecutionProvider"])


def lines(f):
    with open(f, errors="ignore") as h:
        for l in h:
            try:
                x = json.loads(l)
            except ValueError:
                C["unreadable lines"] += 1
                continue
            if isinstance(x, dict) and isinstance(x.get("payload"), dict):
                yield x


# the project's sessions, by the conversation they belong to
heads, parent, dirs = {}, {}, collections.Counter()
for f in sorted(glob.glob(os.path.expanduser(a.root) + "/*sessions/**/*.jsonl", recursive=True)):
    x = next((x for x in lines(f) if x.get("type") == "session_meta"), None)
    p = x["payload"] if x else {}
    if a.project not in re.split(r"[/\\]", str(p.get("cwd") or "")):
        continue
    s = p.get("source")
    sub = s.get("subagent") if isinstance(s, dict) else None
    spawn = sub.get("thread_spawn") if isinstance(sub, dict) else None
    i = str(p.get("id") or f)
    dirs[p["cwd"]] += 1
    heads[i], parent[i] = f, str(p.get("parent_thread_id") or (spawn or {}).get("parent_thread_id") or "")
if not heads:
    sys.exit("no session of that project")


def root(i, n=0):
    return i if n > 20 or not parent.get(i) else root(parent[i], n + 1)


groups = collections.defaultdict(list)
for i in heads:
    groups[root(i)].append(i)
names, picked = sorted(groups), []
rnd.shuffle(names)
for g in names:  # of a large family at most a quarter of the sample
    m = sorted(groups[g])
    rnd.shuffle(m)
    picked += [(g, i) for i in m[: max(1, a.sessions // 4)]]
picked = picked[: a.sessions]
print("sessions of the project", len(heads), "families", len(groups), "taken", len(picked))


def text_of(v):
    if isinstance(v, str):
        return v
    if isinstance(v, list):
        return "\n".join(filter(None, map(text_of, v)))
    if isinstance(v, dict):
        if "image" in str(v.get("type")):
            return "[image]"
        return text_of(v.get("text") if "text" in v else v.get("content") if "content" in v else v.get("output") or "")
    return ""


def stamp(s):
    return time.mktime(time.strptime(s[:19], "%Y-%m-%dT%H:%M:%S")) + float((re.search(r"\.\d+", s) or ["0"])[0]) if s else 0.0


KEEP = ("message", "agent_message", "function_call", "custom_tool_call", "function_call_output", "custom_tool_call_output")
S, texts, t0 = [], {}, {}
for g, i in picked:
    if sum(map(len, texts.values())) > a.million * 1e6:
        break
    items = []
    for x in lines(heads[i]):
        p, k = x["payload"], x["payload"].get("type")
        if x.get("type") == "event_msg" and k == "token_count":
            u = (p.get("info") or {}).get("last_token_usage") or {}
            items.append({"k": "usage", "t": stamp(x.get("timestamp")), "in": u.get("input_tokens"), "cached": u.get("cached_input_tokens"), "out": u.get("output_tokens")})
        if x.get("type") != "response_item" or k not in KEEP:
            continue
        body = p.get("content") if "message" in k else p.get("output") if k.endswith("output") else p.get("input") if "input" in p else p.get("arguments")
        s = re.sub(r"data:[\w/+.-]+;base64,[A-Za-z0-9+/=]+", "[image]", text_of(body))
        h = hashlib.sha256(s.encode("utf-8", "replace")).hexdigest()[:24]
        texts[h] = s
        C[k] += 1
        items.append({"k": k, "t": stamp(x.get("timestamp")), "role": p.get("role"), "name": p.get("name"), "call": p.get("call_id"), "h": h})
    if items:
        t0[g] = min(t0.get(g, 1e18), items[0]["t"])
        S.append({"family": g, "id": i, "items": items})
print("sessions read", len(S), "items", dict(C), "different texts", len(texts), "characters", sum(map(len, texts.values())))

# what to replace: value -> kind
V, here, drop = {}, collections.defaultdict(dict), set()
home, user, host = os.path.expanduser("~"), getpass.getuser(), socket.gethostname()
NOT = re.compile(r"(?i)[x*.<>\-_ ]+|\$.*|null|none|true|false|localhost|root|example|password|changeme|unknown|required|string|dev|home|host|user|person|name|address|site|masked|net|com")


SHAPES = "https://site1.example.net/ user1@example.com 13800000001 host1.example.net 198.18.0.1 person1 address1 name1 masked_00001 id00001 /home/dev [output removed]"


def add(v, kind, least=4, at=None):
    v = v.strip().strip("\"'")
    if len(v) < 2 or NOT.fullmatch(v) or v.lower() in SHAPES:
        return
    if at and (len(v) < least or kind in ("secret", "person") and re.fullmatch(r"[A-Za-z_.@]+", v)):
        here[at][v] = kind
    elif len(v) >= least:
        V.setdefault(v, kind)


add(home, "home"), add(user, "user", 3), add(host, "host"), add(host.split(".")[0], "host")
known = [a.project]
if a.known:
    known += open(os.path.expanduser(a.known), encoding="utf-8").read().split("\n")
for l in map(str.strip, known):
    for v in (l, l.lower(), l.upper(), l.capitalize()) if l and not l.startswith("#") else ():
        add(v, "known", 2)
try:
    for l in open(home + "/.ssh/config"):
        m = re.match(r"\s*(Host|HostName|User)\s+(\S+)", l, re.I)
        if m and m[1].lower() == "user":
            m[2] in ("admin", "ubuntu", "git", "postgres", "centos", "debian") or add(m[2], "user", 3)
        elif m and re.search(r"[\d.-]", m[2]) and not re.search(r"[*?]|github|gitlab\.com", m[2]):
            add(m[2], "ip" if re.fullmatch(r"[\d.]+", m[2]) else "host")
except OSError:
    pass
for k in ("user.name", "user.email"):
    r = subprocess.run(["git", "config", "--global", k], capture_output=True, text=True).stdout.strip()
    if r:
        add(r, "email" if "@" in r else "person", 2)

for d, _ in dirs.most_common(30):  # who wrote the project
    r = subprocess.run(["git", "-C", d, "--no-pager", "log", "--all", "--format=%an%n%ae%n%cn%n%ce"], capture_output=True, text=True, errors="replace") if os.path.isdir(d) else None
    if r and not r.returncode:
        who = set(r.stdout.split("\n"))
        for v in who:
            v and not re.fullmatch(r"[a-z]{1,5}|GitHub|noreply@github\.com", v) and add(v, "email" if "@" in v else "person", 2)
        print("names and addresses from the git history", len(who) - 1)
        break
else:
    print("no git history found: put the names of the people into --known")

WORD = r"(?:passwd|password|pwd|secret|token|api[_-]?key|access[_-]?key|private[_-]?key|credential)"
RX = [
    ("secret", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.S), 0),
    ("secret", re.compile(r"\beyJ[\w-]{10,}\.[\w-]{10,}(?:\.[\w-]+)?"), 0),
    ("secret", re.compile(r"(?i)\b(?:bearer|basic)\s+(?=[a-z.~+/=_-]*\d)([\w.~+/=-]{16,})"), 1),
    ("secret", re.compile(r"\b[a-z][a-z0-9+.-]*://[^\s:/@\"'{}$]*:([^\s/@\"'{}$]{3,})@"), 1),
    ("secret", re.compile(r"(?i)[\w.-]*" + WORD + r"[\w.-]*\\?[\"']?\s*(?:=|:)\s*\\?[\"']([^\"'\\\s]{6,})\\?[\"']"), 1),
    ("secret", re.compile(r"(?im)^\s*[\w.-]*" + WORD + r"\s*[=:][ \t]*([^\s\"'();,{}$<>]{6,})\s*$"), 1),
    ("secret", re.compile(r"(?:PGPASSWORD|MYSQL_PWD|REDISCLI_AUTH)=[\"']?([^\s\"'$]{3,})"), 1),
    ("person", re.compile(r"@author[ \t:]+([^\s<(@*]{2,40}(?: [A-Z][\w.-]+)?)"), 1),
    ("email", re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)*\.[a-z]{2,}\b", re.I), 0),
    ("phone", re.compile(r"(?<![\w.])1[3-9]\d{9}(?![\w.])"), 0),
    ("id", re.compile(r"(?<!\d)[1-9]\d{5}(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx](?!\d)"), 0),
    ("host", re.compile(r"(?i)\b[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:internal|intranet|corp|lan|local)\b"), 0),
    ("host", re.compile(r"(?i)\b(?:https?|wss?|git|ssh|ftp|jdbc:[a-z]+)://(?:[^\s/@\"'<>]*@)?([a-z0-9-]+(?:\.[a-z0-9-]+)+)"), 1),
    ("ip", re.compile(r"(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?![\w.])"), 0),
]
PUBLIC = re.compile(  # sites whose names say nothing about the owner; any other host in an address is replaced, and its domain with it
    r"(?i)(?:^|\.)(?:github|githubusercontent|gitlab|google|googleapis|gstatic|microsoft|oracle|java|openai|chatgpt|anthropic|claude|docker|npmjs|yarnpkg|stackoverflow|baeldung|jetbrains|redis|mysql"
    r"|elastic|mongodb|cloudflare|jsdelivr|unpkg|example|mybatis|baomidou|aliyun|alibabacloud|sonatype|mvnrepository|gradle|swagger|projectreactor|hibernate|jboss|redhat|debian|ubuntu|shields|schema)"
    r"\.(?:com|org|net|io|cn|ai|dev|plus)$|(?:^|\.)(?:apache|maven|spring|w3|xmlsoap|postgresql|python|nodejs|mozilla|wikipedia|kernel|openjdk|junit|slf4j|json-schema|ietf|opentelemetry|kubernetes|eclipse)"
    r"\.(?:org|io|net)$|\.(?:java|xml|class|md|json|yml)$|^[\d.]+$"
)
for h, s in texts.items():
    for kind, rx, n in RX:
        for m in rx.finditer(s):
            v = m[n]
            if kind == "ip":
                try:
                    q = ipaddress.ip_address(v)
                except ValueError:
                    continue
                if q.is_loopback or q.is_unspecified or v.startswith(("255.", "0.")):
                    continue
            if kind == "host" and n:
                if PUBLIC.search(v):
                    continue
                d = v.split(".")
                d = ".".join(d[-3 if len(d) > 2 and d[-2] in ("com", "net", "org", "gov", "edu", "co") else -2 :])
                add(d, "host")
            if kind == "email" and re.search(r"(?i)@(example\.|users\.noreply|anthropic\.com|openai\.com)|\.(java|xml|py|ts|js|sql)$", v):
                continue
            add(v, kind, 6 if kind == "secret" else 2 if kind == "person" else 4, h)


def leaks(files):
    """{name: text} -> [(name, secret, confidence)]; nothing goes over the network."""
    with tempfile.TemporaryDirectory(dir=out) as d:
        os.mkdir(d + "/in")
        for n, s in files.items():
            with open(f"{d}/in/{n}.txt", "w", encoding="utf-8", errors="replace") as h:
                h.write(s)
        r = subprocess.run([a.betterleaks, "fs", d + "/in", "--no-banner", "--silent", "--no-allow-signatures", "--exit-code=0", "-o", d + "/report.jsonl"], capture_output=True, text=True)
        if r.returncode or not os.path.exists(d + "/report.jsonl"):
            sys.exit("betterleaks failed: exit %d" % r.returncode)
        got = [json.loads(l) for l in open(d + "/report.jsonl") if l.strip()]
    try:  # schema 1: a line for each finding, then one for the scan
        scan = [x["scan"] for x in got if "scan" in x]
        assert len(scan) == 1 and scan[0]["state"] == "complete" and all(x["schema_version"] == "1" for x in got)
        res = [(os.path.basename(f["location"]["path"])[:-4], f["match"]["value"], f["confidence"]) for f in (x["finding"] for x in got if "scan" not in x)]
        assert len(res) == scan[0]["num_findings"] and all(n in files and v for n, v, _ in res)
        return res
    except (KeyError, AssertionError, TypeError):
        sys.exit("betterleaks report not as expected (this was written for 2.0.3)")


outputs = {i["h"] for s in S for i in s["items"] if i["k"].endswith("output")}
for h, v, sure in leaks(texts):
    C["betterleaks " + sure] += 1
    add(v, "secret", 6, h)
    if h in outputs and sure in ("high", "medium"):
        drop.add(h)


def chunks(s):
    """Pieces of about 1,500 characters that end at a line end; an overlong line goes in pieces that overlap."""
    b, n = [], 0
    for l in s.splitlines(True):
        for i in range(0, len(l), 1800):
            p = l[max(0, i - 200) : i + 1800]
            if n and (n + len(p) > 2000 or n > 1000 and not p.strip()):
                yield "".join(b)
                b, n = [], 0
            b.append(p)
            n += len(p)
    if b:
        yield "".join(b)


if a.model != "none":
    kinds = {"secret": "secret", "private_person": "person", "private_email": "email", "private_phone": "phone", "private_address": "address", "account_number": "id"}
    todo = collections.defaultdict(list)
    for h, s in texts.items():
        for p in chunks(s) if h not in drop else ():
            if p.strip():
                todo[p].append(h)
    begin, done, total, last = time.time(), 0, sum(map(len, todo)), time.time()
    print("privacy-filter:", total, "characters", flush=True)
    for s, where in todo.items():
        e = tok.encode(s, add_special_tokens=False)
        ids = np.array([e.ids], dtype=np.int64)
        z = net.run(None, {"input_ids": ids, "attention_mask": np.ones_like(ids)})[0][0].astype(np.float64)
        p = np.exp(z - z.max(-1, keepdims=True))
        p /= p.sum(-1, keepdims=True)
        spans = []  # wherever "nothing private" is less than 95% sure; and the surer, often shorter, part of it
        for cut in (0.95, 0.5):
            spans.append([-1, -1, ""])
            for (i, j), q in zip(e.offsets, p):
                if q[0] < cut and j > i:
                    k = LABEL[int(q[1:].argmax()) + 1]
                    if spans[-1][2] == k and i <= spans[-1][1]:
                        spans[-1][1] = j
                    else:
                        spans.append([i, j, k])
        for i, j, k in spans:
            if k not in kinds:
                continue
            more = re.compile(r"[^\s\"'`,;()<>]" if k == "secret" else r"[A-Za-z0-9_]")  # to whole words
            while i > 0 and s[i].isascii() and more.match(s[i]) and s[i - 1].isascii() and more.match(s[i - 1]):
                i -= 1
            while 0 < j < len(s) and s[j - 1].isascii() and more.match(s[j - 1]) and s[j].isascii() and more.match(s[j]):
                j += 1
            v = re.sub(r"^@?[Aa]uthors?\b[: ]*", "", s[i:j].strip()) if k == "private_person" else s[i:j].strip()
            number = re.fullmatch(r"[\d.: ()+-]*", v)
            if k in ("private_phone", "account_number"):
                good = len(re.findall(r"\d", v)) >= 7
            else:
                good = not number and not re.fullmatch(r"(?:sha256:)?[0-9a-f]{40}|(?:sha256:)?[0-9a-f]{64}|@[A-Z]\w+", v)
            if good:
                C["privacy-filter " + k] += 1
                for h in where:
                    add(v, kinds[k], 8 if k == "secret" else 2 if any(ord(c) > 0x2E7F for c in v) else 5, h)
        done += len(s)
        if time.time() - last > 30:
            last = time.time()
            print("  %.0f%%, %.0f min left" % (100 * done / total, (last - begin) / done * (total - done) / 60), flush=True)

# substitutes: the same shape, so that code and logs still read as such
num = collections.Counter()


def fake(v, kind):
    if v == home:
        return "/home/dev"
    num[kind] += 1
    n = num[kind]
    if kind == "ip":
        return "198.%d.%d.%d" % (18 + n // 62500 % 2, n // 250 % 250, n % 250 + 1)
    return {"email": f"user{n}@example.com", "phone": "1380000%04d" % (n % 10000), "id": "ID%016d" % n, "host": f"host{n}.example.net", "user": "dev", "person": f"Person{n}", "address": f"Address{n}",
            "known": f"Name{n}"}.get(kind, f"MASKED_{n:05d}")


def word(v):
    if V.get(v) == "known" and len(v) > 3:  # also inside a longer name
        return re.escape(v)
    b = r"(?<![A-Za-z0-9])" if v[0].isascii() and v[0].isalnum() else ""
    return b + re.escape(v) + (r"(?![A-Za-z0-9])" if v[-1].isascii() and v[-1].isalnum() else "")


F = {v: fake(v, k) for v, k in V.items()}
order = sorted(F, key=len, reverse=True)
parts = [re.compile("|".join(map(word, order[i : i + 400]))) for i in range(0, len(order), 400)]


own = {h: {v: F.get(v) or fake(v, k) for v, k in d.items()} for h, d in here.items()}
own = {h: (re.compile("|".join(map(word, sorted(d, key=len, reverse=True)))), d) for h, d in own.items()}


def mask(s, h=None):
    if h in own:
        s = own[h][0].sub(lambda m: own[h][1][m[0]], s)
    for _ in range(3):
        b = s
        for rx in parts:
            s = rx.sub(lambda m: F[m[0]], s)
        if s == b:
            break
    return s


M = {h: "[output removed]" if h in drop else mask(s, h) for h, s in texts.items()}
dirty = lambda h, s: any(rx.search(s) for rx in parts) or h in own and bool(own[h][0].search(s))
stuck = {h for h, s in M.items() if dirty(h, s)}
for h in stuck:
    M[h] = "[output removed]"
left = sum(dirty(h, s) for h, s in M.items())
again = {h for h, v, _ in leaks(M) if "MASKED_" not in v}
for h in again:  # a finding that only shows after the masking: that text goes too
    M[h] = "[output removed]"
left2 = len([v for _, v, _ in leaks(M) if "MASKED_" not in v]) if again else 0
print("values replaced, by kind", dict(collections.Counter(V.values())), "in one text only", sum(map(len, here.values())), "texts removed", len(drop | again | stuck))
print("found", {k: v for k, v in C.items() if "privacy" in k or "betterleaks" in k})
if left or left2:
    sys.exit(f"NOT WRITTEN: {left} texts still hold a value found, {left2} findings left")

fam = {g: n for n, g in enumerate(dict.fromkeys(s["family"] for s in S))}
with open(out + "/sessions.tmp", "w", encoding="utf-8", errors="replace") as h:
    for n, s in enumerate(S):
        rows = []
        for i in s["items"]:
            r = {k: v for k, v in i.items() if v is not None and k not in ("h", "t", "call")}
            r["t"] = round(i["t"] - t0[s["family"]], 3)
            if i.get("call"):
                r["call"] = hashlib.sha256(i["call"].encode()).hexdigest()[:12]
            if i.get("name"):
                r["name"] = mask(str(i["name"]))
            if "h" in i:
                r["text"] = M[i["h"]]
            rows.append(r)
        h.write(json.dumps({"family": fam[s["family"]], "session": n, "main": s["id"] == s["family"], "model_filter": a.model != "none", "items": rows}, ensure_ascii=False) + "\n")
os.replace(out + "/sessions.tmp", out + "/sessions.jsonl")
subs = re.compile("|".join(map(re.escape, sorted(set(F.values()) | {f for _, d in own.values() for f in d.values()}, key=len, reverse=True))))
hit, miss = [h for h in M if subs.search(M[h])], [h for h in M if not subs.search(M[h]) and len(M[h]) > 200]
with open(out + "/review.txt", "w", encoding="utf-8", errors="replace") as h:
    for t, L in (("REPLACED", hit), ("NOTHING FOUND", miss)):
        for n, k in enumerate(rnd.sample(L, min(len(L), 40))):
            m = subs.search(M[k])
            at = max(0, m.start() - 300) if m else rnd.randrange(max(1, len(M[k]) - 600))
            h.write(f"\n===== {t} {n + 1}\n{M[k][at : at + 700]}\n")

SHOW = "const let await tools text exec_command write_stdin apply_patch cmd JSON parse stringify bash sh cat rg sed git python3 import from return async function".split()


def shape(s):
    s = re.sub(r"[^\x00-\x7f]+|\d+", "0", re.sub(r"[\"'\x60].*", "Q", s.strip().split("\n")[0][:80]))
    return re.sub(r"[A-Za-z_$][\w$]*", lambda m: m[0] if m[0] in SHOW else "a", s)[:60]


forms = collections.Counter(shape(M[i["h"]]) for s in S for i in s["items"] if i["k"] == "custom_tool_call" and i.get("name") == "exec")
print("exec forms", [(n, f) for f, n in forms.most_common(12)])
print("written", out + "/sessions.jsonl", os.path.getsize(out + "/sessions.jsonl") >> 20, "MiB; model filter", "NOT RUN" if a.model == "none" else "run")

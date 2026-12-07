#!/usr/bin/env python3
"""Q4-17 / XB-01 needle retrieval against an astral serve-qwen4 server (v3.0.236).

Usage: q4_needle.py <url> <corpus.txt> <tokens> <depth> <key> [--mode single|vt] [--wording neutral|secret]
                    [--max-tokens N] [--effort off|low|high|xhigh] [--full out.json]

The haystack is the start of <corpus.txt> (T17's corpus, as Inkling's T17 / T44), cut at a line break so the whole chat
request (Qwen4 template, the given effort) has between FIT_LO * tokens and tokens prompt tokens, counted by the
server's /tokenize. One json line per case: target and actual prompt tokens, the answer's head, found (the key in
the content), found_any (in content or reasoning) and the finish reason.

  single  Inkling's T44 needle: one fact line at <depth> ("neutral": RULER's magic number; "secret": T17's pass key).
  vt      two-hop variable tracking (after RULER's VT): "VAR A = <key>." at <depth> / 2, "VAR B = VAR A." at <depth>,
          "VAR C = VAR B." at (1 + <depth>) / 2; the question asks for the value of C (both hops are needed).
"""
import json
import sys
import urllib.request

FIT_LO = 0.995
FACTS = {"neutral": ("The special magic number for this document is %s.", "What is the special magic number"),
         "secret": ("The secret pass key is %s. Remember it.", "What is the secret pass key")}
VT_NAMES = ("QPZ", "MKD", "RTL")


def post(url, path, body, timeout=3600):
    req = urllib.request.Request(url + path, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(req, timeout=timeout))


def insert(hay, frac, line):
    at = hay.rfind("\n", 0, int(len(hay) * frac)) + 1
    return hay[:at] + "\n" + line + "\n" + hay[at:]


def build(text, chars, depth, key, mode, wording):
    hay = text[:chars]
    hay = hay[:hay.rfind("\n") + 1] if "\n" in hay else hay
    if mode == "single":
        fact, ask = FACTS[wording]
        doc = insert(hay, depth, fact % key)
        return doc + "\n\n" + ask + " mentioned in the text above? Answer with the number only."
    a, b, c = VT_NAMES
    # Later insertions first, so earlier fractions still refer to the unmodified haystack positions.
    doc = insert(hay, (1 + depth) / 2, "VAR %s = VAR %s." % (c, b))
    doc = insert(doc, depth, "VAR %s = VAR %s." % (b, a))
    doc = insert(doc, depth / 2, "VAR %s = %s." % (a, key))
    return doc + "\n\nThe text above assigns variables with lines of the form \"VAR X = ...\". What is the numeric value of VAR %s? Answer with the number only." % c


def fit(make, count, limit, chars, tokens):
    """The longest prompt (make(chars), cut at a line break) with at most `tokens` tokens: proportional steps until
    the count is bracketed, then bisection on chars; stops once the count is in [FIT_LO * tokens, tokens]."""
    lo, hi, best = 0, limit + 1, None
    c = min(limit, chars)
    for _ in range(40):
        q = make(c)
        n = count(q)
        if n <= tokens:
            if best is None or n > best[1]:
                best = (q, n)
            if n >= FIT_LO * tokens:
                break
            if c >= limit:
                raise SystemExit("corpus too short for %d tokens (%d at its end)" % (tokens, n))
            lo = max(lo, c)
        else:
            hi = min(hi, c)
        nxt = int(c * (tokens * (1 + FIT_LO) / 2) / n)
        nxt = nxt if lo < nxt < hi else (lo + hi) // 2
        if hi - lo <= 1 or nxt == c:
            break
        c = min(limit, nxt)
    if best is None:
        raise SystemExit("no prompt of at most %d tokens" % tokens)
    return best


def run(url, corpus, tokens, depth, key, mode="single", wording="neutral", max_tokens=64, effort="off", full=None):
    tokens, depth = int(tokens), float(depth)
    text = open(corpus, encoding="utf-8").read()
    chars = min(len(text), int(tokens * 3.6))

    def count(q):
        return post(url, "/tokenize", {"messages": [{"role": "user", "content": q}], "reasoning_effort": effort})["count"]

    q, n = fit(lambda c: build(text, c, depth, key, mode, wording), count, len(text), chars, tokens)
    body = {"model": "qwen4", "messages": [{"role": "user", "content": q}], "max_tokens": int(max_tokens), "temperature": 0,
            "reasoning_effort": effort}
    r = post(url, "/v1/chat/completions", body)
    if full:
        with open(full, "w") as f:
            json.dump(r, f, ensure_ascii=False)
    msg = r["choices"][0]["message"]
    content, reasoning = msg.get("content") or "", msg.get("reasoning_content") or ""
    out = {"mode": mode, "wording": wording, "tokens_target": tokens, "depth": depth, "key": str(key), "effort": effort,
           "prompt_tokens_fit": n, "prompt_tokens": r.get("usage", {}).get("prompt_tokens"), "fit_ok": FIT_LO * tokens <= n <= tokens,
           "answer": content[:80], "found": str(key) in content, "found_any": str(key) in content + " " + reasoning,
           "finish": r["choices"][0].get("finish_reason")}
    print(json.dumps(out))
    return out


def main(argv):
    if len(argv) < 5:
        raise SystemExit(__doc__)
    opts = {"--mode": "single", "--wording": "neutral", "--max-tokens": "64", "--effort": "off", "--full": None}
    rest = argv[5:]
    while rest:
        if rest[0] not in opts or len(rest) < 2:
            raise SystemExit("bad option " + rest[0])
        opts[rest[0]] = rest[1]
        rest = rest[2:]
    if opts["--mode"] not in ("single", "vt") or opts["--wording"] not in FACTS:
        raise SystemExit("bad mode or wording")
    o = run(argv[0], argv[1], argv[2], argv[3], argv[4], opts["--mode"], opts["--wording"], int(opts["--max-tokens"]),
            opts["--effort"], opts["--full"])
    return 0 if o["fit_ok"] else 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

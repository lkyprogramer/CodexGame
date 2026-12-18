#!/usr/bin/env python3
"""L1 HX32 (v3.0.425) long-context decode probe for B-class candidates, whose text differs between arms: one corpus document
fitted by /tokenize to <tokens> (as q4_http_ux2.py, with a system line naming <tag>), then N greedy questions on it, each on a
different twelfth of the document (so N different answers), streamed one after another with the document as the shared prefix
(after the first, each request is a short append under the server's prefix reuse). Effort off, temperature 0, max_tokens M.
Per request (one json line): first_valid_ms, total_ms, usage, finish, the content hash, and decode_ms_per_token
= (total_ms - first_valid_ms) / (completion_tokens - 1). Aggregating over the N answers averages out how fast each text drafts.

Usage: q4_http_dec.py <url> <corpus.txt> <tokens> <tag> <out.jsonl> [--n N] [--max-tokens M]
Exit 0 when every request returned 200 with at least 32 completion tokens, 3 otherwise.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import q4_http_ux2 as ux  # noqa: E402


def ask(i, n):
    return ("\n\nDivide the text above into %d equal parts. In about 150 words, describe what happens in part %d, naming the "
            "people and places involved." % (n, i + 1))


def main(argv):
    if len(argv) < 5:
        raise SystemExit(__doc__)
    url, corpus, tokens, tag, out_path = argv[0], argv[1], int(argv[2]), argv[3], argv[4]
    n, maxt = 12, 256
    rest = argv[5:]
    while rest:
        if rest[0] == "--n":
            n = int(rest[1])
        elif rest[0] == "--max-tokens":
            maxt = int(rest[1])
        else:
            raise SystemExit("unknown option " + rest[0])
        rest = rest[2:]
    text = open(corpus, encoding="utf-8").read()
    system = {"role": "system", "content": "Session %s. Answer from the document only." % tag}

    def make(chars, i=0):
        return [system, {"role": "user", "content": text[:chars] + ask(i, n)}]

    chars, count = ux.fit(url, make, tokens - 64, "off")
    rc = 0
    with open(out_path, "a", encoding="utf-8") as out:
        for i in range(n):
            body = {"model": "qwen4", "messages": make(chars, i), "max_tokens": maxt, "temperature": 0, "reasoning_effort": "off"}
            r = ux.stream(url, body)
            ct = ((r.get("usage") or {}).get("completion_tokens") or 0)
            dec = None
            if r["status"] == 200 and r.get("first_valid_ms") is not None and ct > 1:
                dec = (r["total_ms"] - r["first_valid_ms"]) / (ct - 1)
            ok = r["status"] == 200 and ct >= 32 and r.get("finish") in ("stop", "length") and not r.get("stream_error")
            rc = rc if ok else 3
            rec = {"tag": tag, "tokens_target": tokens, "prompt_chars": chars, "prompt_tokens_fit": count, "q": i, "status": r["status"],
                   "ok": ok, "first_valid_ms": r.get("first_valid_ms"), "total_ms": r.get("total_ms"), "usage": r.get("usage"),
                   "finish": r.get("finish"), "decode_ms_per_token": dec, "content_sha": ux.sha(r.get("content") or ""), "id": r.get("id"),
                   "error": r.get("error") or r.get("stream_error")}
            out.write(json.dumps(rec) + "\n")
            out.flush()
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

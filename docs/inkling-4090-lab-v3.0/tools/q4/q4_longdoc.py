#!/usr/bin/env python3
"""Q4-17 M2a long-document inputs from T17's corpus (the text of Inkling's T17 / T44), tokenized by Qwen4 (v3.0.236).

Usage: q4_longdoc.py <tokenizer.json> <corpus.txt> <out dir> [--bins 8192,16384,...] [--scored N] [--prompts 131072,204800]

Writes into <out dir> (which must not exist):
  ids.json            all of the corpus's Qwen4 ids (no special tokens) and their count
  doc_<n>.ids         the first n ids, space separated (qwen4-spec / qwen4-gpu @file), one per --prompts value
  lb_jobs.jsonl       xm-score E1 jobs, one per bin L: ids[:L + scored], first = L (the NLL of the scored tokens after a
                      prefix of L tokens of the same document); row: item "lb/t17/<L>", window_sha256 (of the ids, u32 LE),
                      first_scored_byte, tokens
  manifest.json       corpus sha256, tokenizer sha256, counts, bins, files and their sha256
Run with the Qwen4 tokenizer's Python environment (tokenizers); -I.
"""
import hashlib
import json
import os
import struct
import sys


def sha(b):
    return hashlib.sha256(b).hexdigest()


def main(argv):
    if len(argv) < 3:
        raise SystemExit(__doc__)
    tok_path, corpus, out = argv[:3]
    bins, scored, prompts = [8192, 16384, 32768, 65536, 126976], 4096, [131072, 204800]
    rest = argv[3:]
    while rest:
        if rest[0] == "--bins":
            bins = [int(x) for x in rest[1].split(",")]
        elif rest[0] == "--scored":
            scored = int(rest[1])
        elif rest[0] == "--prompts":
            prompts = [int(x) for x in rest[1].split(",")]
        else:
            raise SystemExit("unknown argument " + rest[0])
        rest = rest[2:]
    from tokenizers import Tokenizer
    os.makedirs(out)
    tk = Tokenizer.from_file(tok_path)
    raw = open(corpus, "rb").read()
    text = raw.decode("utf-8")
    ids = tk.encode(text, add_special_tokens=False).ids
    need = max(max(prompts), max(b + scored for b in bins))
    if len(ids) < need:
        raise SystemExit("corpus has %d Qwen4 tokens, need %d" % (len(ids), need))
    files = {}

    def put(name, data):
        with open(os.path.join(out, name), "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        files[name] = sha(data)

    put("ids.json", json.dumps({"count": len(ids), "ids": ids}).encode())
    for n in prompts:
        put("doc_%d.ids" % n, " ".join(map(str, ids[:n])).encode())
    jobs = []
    for b in bins:
        w = ids[:b + scored]
        pre = len(tk.decode(ids[:b], skip_special_tokens=False).encode("utf-8"))
        full = len(tk.decode(w, skip_special_tokens=False).encode("utf-8"))
        item = "lb/t17/%d" % b
        row = {"item": item, "window_sha256": sha(struct.pack("<%dI" % len(w), *w)), "first_scored_byte": pre, "tokens": len(w)}
        jobs.append(json.dumps({"item": item, "kind": "e1l", "ids": w, "first": b, "prompt_bytes": full,
                                "scored_bytes": full - pre, "row": row}))
    put("lb_jobs.jsonl", ("\n".join(jobs) + "\n").encode())
    man = {"corpus": corpus, "corpus_sha256": sha(raw), "corpus_bytes": len(raw), "tokenizer": tok_path,
           "tokenizer_sha256": sha(open(tok_path, "rb").read()), "qwen4_tokens": len(ids), "bins": bins, "scored": scored,
           "prompts": prompts, "files": files}
    put("manifest.json", json.dumps(man, indent=1).encode())
    print(json.dumps({k: man[k] for k in ("qwen4_tokens", "corpus_bytes", "bins", "scored", "prompts")}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

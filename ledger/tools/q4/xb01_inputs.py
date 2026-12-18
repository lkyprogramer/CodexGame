#!/usr/bin/env python3
"""XB-01 inputs from T17's corpus (v3.0.236): the same-token and the same-text prompts for Inkling and Qwen4.

Usage: xb01_inputs.py <inkling ids.json> <inkling tokenizer.json> <qwen4 tokenizer.json> <corpus.txt> <out dir>

T17's ids.json holds Inkling's ids of the corpus as Inkling's T17 / T44 / T53 used them. They are not exactly
tokenizers' encode of corpus.txt: the corpus has literal chat markers ("<|end|>") and escapes that decode differently
(from about char 104,024), so the same text is defined by decoding: text_L = Inkling's decode of its first L ids.
Tiers L = 1,024 / 8,192 / 16,384 / 32,768 / 65,536 / 131,072 / 163,840 / 204,800.
  tok_<L>.ink.ids / tok_<L>.q4.ids     the first L ids of ids.json / of Qwen4's encode of corpus.txt (as
                                       q4_longdoc.py): the same token count, different text
  txt_<L>.ink.ids / txt_<L>.q4.ids     Inkling's first L ids, and Qwen4's encode of text_L: the same text
manifest.json: per file its sha256, token count and text bytes; the corpus and tokenizer sha256. Needs tokenizers; -I.
"""
import hashlib
import json
import os
import sys

TIERS = (1024, 8192, 16384, 32768, 65536, 131072, 163840, 204800)


def sha(b):
    return hashlib.sha256(b).hexdigest()


def main(argv):
    if len(argv) != 5:
        raise SystemExit(__doc__)
    ink_ids_p, ink_tok_p, q4_tok_p, corpus_p, out = argv
    from tokenizers import Tokenizer
    os.makedirs(out)
    with open(ink_ids_p) as f:
        ink = json.load(f)
    ink = ink["ids"] if isinstance(ink, dict) else ink
    tk_i, tk_q = Tokenizer.from_file(ink_tok_p), Tokenizer.from_file(q4_tok_p)
    raw = open(corpus_p, "rb").read()
    text = raw.decode("utf-8")
    q4 = tk_q.encode(text, add_special_tokens=False).ids
    if len(ink) < max(TIERS) or len(q4) < max(TIERS):
        raise SystemExit("corpus too short: %d / %d" % (len(ink), len(q4)))
    man = {"corpus_sha256": sha(raw), "inkling_ids_sha256": sha(open(ink_ids_p, "rb").read()),
           "inkling_tokenizer_sha256": sha(open(ink_tok_p, "rb").read()), "qwen4_tokenizer_sha256": sha(open(q4_tok_p, "rb").read()),
           "inkling_tokens": len(ink), "qwen4_tokens": len(q4), "files": {}}

    def put(name, ids, nbytes):
        data = " ".join(map(str, ids)).encode()
        with open(os.path.join(out, name), "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        man["files"][name] = {"sha256": sha(data), "tokens": len(ids), "text_bytes": nbytes}

    for L in TIERS:
        ti = tk_i.decode(ink[:L], skip_special_tokens=False)
        put("tok_%d.ink.ids" % L, ink[:L], len(ti.encode("utf-8")))
        put("tok_%d.q4.ids" % L, q4[:L], len(tk_q.decode(q4[:L], skip_special_tokens=False).encode("utf-8")))
        put("txt_%d.ink.ids" % L, ink[:L], len(ti.encode("utf-8")))
        same = tk_q.encode(ti, add_special_tokens=False).ids
        put("txt_%d.q4.ids" % L, same, len(ti.encode("utf-8")))
    with open(os.path.join(out, "manifest.json"), "w") as f:
        json.dump(man, f, indent=1)
        f.flush()
        os.fsync(f.fileno())
    print(json.dumps({k: v["tokens"] for k, v in man["files"].items() if k.startswith("txt_") and k.endswith("q4.ids")}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

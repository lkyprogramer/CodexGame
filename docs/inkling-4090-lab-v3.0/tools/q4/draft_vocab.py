#!/usr/bin/env python3
"""L1 (v3.0.422): a token-id list for the draft's LM head subset (ASTRAL_Q4_DRAFT_VOCAB).

Tokenizes text corpora with the checkpoint's tiktoken ranks (the pre-tokenizer pattern approximated with the standard
library's re: letters as [^\W\d_], numbers as \d), counts token ids, and reports, per corpus, how many held-out tokens
(files whose sha256 starts with 0-2 of 0-f) two rules cover at several sizes N:
  rank  token ids below N (BPE merge order) plus the special tokens;
  freq  the N most frequent ids on the training files, ties and unseen ids in rank order, plus the special tokens.

usage: draft_vocab.py MODEL_DIR --corpus name=glob[,glob...] ... [--sizes 16384,32768] [--out FILE --rule freq --n N]
       draft_vocab.py MODEL_DIR --decode ID[,ID...]
       draft_vocab.py MODEL_DIR --encode glob[,glob...] --n N    (the first N tokens of the held-out files, one line)
"""
import base64, collections, glob, hashlib, json, os, re, sys

PAT = re.compile(r"(?i:'s|'t|'re|'ve|'m|'ll|'d)|(?:[^\r\n\w]|_)?[^\W\d_]+|\d| ?(?:[^\s\w]|_)+[\r\n]*|\s*[\r\n]+|\s+(?!\S)|\s+")


def load(model_dir):
    ranks = {}
    with open(os.path.join(model_dir, "tiktoken.model"), "rb") as f:
        for line in f:
            if line.strip():
                tok, r = line.split()
                ranks[base64.b64decode(tok)] = int(r)
    cfg = json.load(open(os.path.join(model_dir, "tokenizer_config.json"), encoding="utf-8"))
    special = sorted(int(k) for k in cfg.get("added_tokens_decoder", {}))
    return ranks, special


def bpe(piece, ranks):
    parts = [piece[i:i + 1] for i in range(len(piece))]
    while len(parts) > 1:
        best, at = None, -1
        for i in range(len(parts) - 1):
            r = ranks.get(parts[i] + parts[i + 1])
            if r is not None and (best is None or r < best):
                best, at = r, i
        if best is None:
            break
        parts[at:at + 2] = [parts[at] + parts[at + 1]]
    return [ranks[p] for p in parts]


def encode(text, ranks, cache):
    out = []
    for m in PAT.finditer(text):
        b = m.group(0).encode("utf-8")
        ids = cache.get(b)
        if ids is None:
            ids = [ranks[b]] if b in ranks else bpe(b, ranks)
            cache[b] = ids
        out.extend(ids)
    return out


def main(argv):
    model_dir, corpora, sizes, out, rule, n, decode, enc = argv[0], [], [16384, 24576, 32768, 49152, 65536, 98304], None, "freq", 32768, None, None
    i = 1
    while i < len(argv):
        a, v = argv[i], argv[i + 1]
        if a == "--corpus":
            name, globs = v.split("=", 1)
            corpora.append((name, sorted({p for g in globs.split(",") for p in glob.glob(g, recursive=True) if os.path.isfile(p)})))
        elif a == "--sizes":
            sizes = [int(x) for x in v.split(",")]
        elif a == "--out":
            out = v
        elif a == "--rule":
            rule = v
        elif a == "--n":
            n = int(v)
        elif a == "--encode":
            enc = v
        elif a == "--decode":
            decode = [int(x) for x in v.split(",")]
        else:
            raise SystemExit("unknown option " + a)
        i += 2
    ranks, special = load(model_dir)
    if enc:
        files = sorted({p for g in enc.split(",") for p in glob.glob(g, recursive=True) if os.path.isfile(p)})
        files = [p for p in files if hashlib.sha256(p.encode()).hexdigest()[0] in "012"]
        files.sort(key=lambda p: -os.path.getsize(p))
        ids, cache = [], {}
        for p in files:
            ids += encode(open(p, encoding="utf-8").read(), ranks, cache)
            if len(ids) >= n:
                break
        print(" ".join(str(t) for t in ids[:n]))
        return
    if decode:
        inv = {r: b for b, r in ranks.items()}
        for t in decode:
            print(t, repr(inv.get(t, b"<special>").decode("utf-8", "replace")))
        return
    cache, train, held = {}, collections.Counter(), {}
    for name, files in corpora:
        h = collections.Counter()
        ntok = 0
        for p in files:
            try:
                text = open(p, encoding="utf-8").read()
            except (UnicodeDecodeError, OSError):
                continue
            ids = encode(text, ranks, cache)
            ntok += len(ids)
            if hashlib.sha256(p.encode()).hexdigest()[0] in "012":
                h.update(ids)
            else:
                train.update(ids)
        held[name] = h
        print("%-6s files %5d tokens %9d held-out %8d distinct %6d" % (name, len(files), ntok, sum(h.values()), len(h)))
    spec = set(special)
    order_freq = [t for t, _ in sorted(train.items(), key=lambda kv: (-kv[1], kv[0]))]
    seen = set(order_freq)
    order_freq += [t for t in range(len(ranks)) if t not in seen]

    def subset(r, size):
        return (set(range(size)) if r == "rank" else set(order_freq[:size])) | spec

    print("covered held-out tokens (percent)")
    print("%-6s %6s " % ("rule", "N") + " ".join("%8s" % name for name, _ in corpora))
    for r in ("rank", "freq"):
        for size in sizes:
            s = subset(r, size)
            row = []
            for name, _ in corpora:
                h = held[name]
                tot = sum(h.values())
                row.append("%8.3f" % (100.0 * sum(c for t, c in h.items() if t in s) / tot if tot else float("nan")))
            print("%-6s %6d " % (r, size) + " ".join(row))
    if out:
        s = sorted(subset(rule, n))
        with open(out, "w") as f:
            f.write("\n".join(str(t) for t in s) + "\n")
        print("wrote %d ids (%s, N %d) to %s" % (len(s), rule, n, out))


if __name__ == "__main__":
    main(sys.argv[1:])

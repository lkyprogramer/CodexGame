"""Q4-TK step 0: does tokenizer-compat/tokenizer.json (HF tokenizers) give the official tiktoken ids?

The tiktoken Encoding is built here from the same arguments as Qwen4Tokenizer (tokenization_qwen4.py,
849378c) without importing the downloaded module. Usage: q4_tok_parity.py <tiktoken.model> <tokenizer.json>
<official tokenizer_config.json> <out.json> <text files...>
"""
import json, sys, random, os, hashlib
import tiktoken
from tiktoken.load import load_tiktoken_bpe
from tokenizers import Tokenizer

PAT = (
    r"(?i:'s|'t|'re|'ve|'m|'ll|'d)"
    r"|[^\r\n\p{L}\p{N}]?[\p{L}\p{M}]+"
    r"|\p{N}"
    r"| ?[^\s\p{L}\p{M}\p{N}]+[\r\n]*"
    r"|\s*[\r\n]+"
    r"|\s+(?!\S)"
    r"|\s+"
)
tik_path, tj_path, cfg_path, out_path, *files = sys.argv[1:]
ranks = load_tiktoken_bpe(tik_path)
cfg = json.load(open(cfg_path))
known = {int(k): v["content"] for k, v in cfg.get("added_tokens_decoder", {}).items()}
first = len(ranks)
specials = {known.get(i, f"<|reserved_token_{i}|>"): i for i in range(first, first + 276)}
enc = tiktoken.Encoding(name="qwen4", pat_str=PAT, mergeable_ranks=ranks, special_tokens=specials)
assert enc.n_vocab == 248320, enc.n_vocab
hf = Tokenizer.from_file(tj_path)

bs = list(range(ord("!"), ord("~") + 1)) + list(range(0xa1, 0xac + 1)) + list(range(0xae, 0xff + 1))
cs = bs[:]
n = 0
for b in range(256):
    if b not in bs:
        bs.append(b); cs.append(256 + n); n += 1
b2u = {b: chr(c) for b, c in zip(bs, cs)}
hv = hf.get_vocab(with_added_tokens=True)
inv = {i: t for t, i in hv.items()}
vocab_bad = [i for i in range(first) if inv.get(i) != "".join(b2u[x] for x in enc.decode_single_token_bytes(i))]
special_bad = [(i, s, inv.get(i)) for s, i in specials.items() if inv.get(i) != s]

texts = []
for f in files:
    try:
        t = open(f, encoding="utf-8").read()
    except Exception:
        continue
    texts += [t[i:i + 4000] for i in range(0, len(t), 4000)]
C = chr
edge = [
    "Hello world", " leading", "trailing  ", "a  b   c    d", "\n\n\n", "x\r\ny\r\n\r\nz", "\t\tindent\n    code()",
    "I'M HERE, YOU'LL SEE, it's", "don" + C(0x2019) + "t smart quote", "1234567890 3.14159 -42 1e10 " + C(0x661) + C(0x662) + " " + C(0x2167),
    "中文测试，标点。“引号”（括号）", "日本語のテキストです。カタカナ", "한국어 텍스트", "Ελληνικά Кириллица עברית العربية",
    "e" + C(0x301) + " a" + C(0x308) + " combining", "नमस्ते दुनिया", C(0x1f44d) + C(0x1f3fd) + " " + C(0x1f468) + C(0x200d) + C(0x1f469),
    C(0x200b) + C(0x200d) + C(0xfeff) + " zero width", "<|im_end|> literal special text", "<|endoftext|><|im_start|>",
    "  \n  \n\t " + C(0x3000) + "全角空格", "def f(x):\n    return x**2  # comment\n", "SELECT * FROM t WHERE a='x';",
    "$$\\int_0^1 x^2 dx = \\frac{1}{3}$$", "a" * 3000, " " * 513, C(0x1f600) * 300, "ab" * 1000,
]
rng = random.Random(4)
blocks = [(0x20, 0x7e), (0xa0, 0x24f), (0x370, 0x3ff), (0x400, 0x4ff), (0x590, 0x6ff), (0x900, 0x97f), (0x3040, 0x30ff),
          (0x4e00, 0x9fff), (0xac00, 0xd7a3), (0x1f300, 0x1faff), (0x300, 0x36f), (0x2000, 0x206f), (0x10000, 0x1007f)]
fuzz = []
for _ in range(3000):
    s = []
    for _ in range(rng.randrange(1, 40)):
        lo, hi = rng.choice(blocks)
        s.append(chr(rng.randrange(lo, hi + 1)))
        if rng.random() < 0.2:
            s.append(rng.choice([" ", "  ", "\n", "\t", "'s", "1", "\r\n"]))
    fuzz.append("".join(s))

def cmp(group, items, allow_special):
    bad, toks, nbytes = [], 0, 0
    for t in items:
        a = enc.encode(t, allowed_special="all") if allow_special else enc.encode(t, disallowed_special=())
        b = hf.encode(t, add_special_tokens=False).ids
        toks += len(a); nbytes += len(t.encode())
        if a != b:
            k = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
            bad.append({"text": t[:120], "at": k, "tiktoken": a[max(0, k - 2):k + 4], "hf": b[max(0, k - 2):k + 4], "len": [len(a), len(b)]})
    return {"group": group, "texts": len(items), "tokens": toks, "bytes": nbytes, "mismatch": len(bad), "examples": bad[:5]}

res = [cmp("files", [t for t in texts if "<|" not in t], False), cmp("edge", [t for t in edge if "<|" not in t], False),
       cmp("fuzz", fuzz, False), cmp("specials", [t for t in edge if "<|" in t], True)]
out = {"tiktoken_model_sha256": hashlib.sha256(open(tik_path, "rb").read()).hexdigest(),
       "tokenizer_json_sha256": hashlib.sha256(open(tj_path, "rb").read()).hexdigest(),
       "n_vocab": enc.n_vocab, "base_tokens": first, "vocab_surface_mismatch": len(vocab_bad), "vocab_bad_examples": vocab_bad[:10],
       "special_mismatch": len(special_bad), "special_bad_examples": special_bad[:10], "hf_vocab_size": hf.get_vocab_size(with_added_tokens=True),
       "files": len(files), "results": res}
json.dump(out, open(out_path, "w"), ensure_ascii=False, indent=1)
print(json.dumps({k: v for k, v in out.items() if k != "results"}, ensure_ascii=False))
for r in res:
    print(json.dumps(r, ensure_ascii=False)[:1500])
